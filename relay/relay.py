#!/usr/bin/env python3
"""Local retry relay for Codex /responses.

Listens on http://127.0.0.1:<port> and forwards to
https://chatgpt.com/backend-api/codex, retrying when the upstream answers
with a server-overload ("Selected model is at capacity") response instead of
handing that failure straight to Codex.

Byte-transparent by default: request bodies and auth headers are forwarded
untouched. With --image-budget, older images are replaced by text markers and
the current turn's images are recompressed to fit the budget. Only the very
start of the SSE stream is inspected to decide whether the attempt succeeded.
"""

import argparse
import base64
import gzip
import contextlib
import email.utils
import hashlib
import hmac
import http.client
import io
import json
import math
import os
import random
import re
import select
import socket
import socketserver
import sys
import threading
import time
import zlib
from collections import OrderedDict
from urllib.parse import urlsplit, parse_qs
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

try:
    from PIL import Image
except Exception:  # Pillow is optional; image budget still drops old images
    Image = None

HOP_BY_HOP = {
    "connection",
    "proxy-connection",
    "keep-alive",
    "te",
    "trailer",
    "transfer-encoding",
    "upgrade",
    "host",
    "content-length",
    "accept-encoding",
}

OVERLOAD_CODES = {
    "server_overloaded",      # response.failed / response.error
    "server_is_overloaded",   # bare {"type":"error"} event (observed on real traffic)
    "service_unavailable_error",
    "flex_unavailable",
    "queue_full",
}

IMAGE_DATA_URL = re.compile(r"data:image/(?:png|jpeg|jpg|webp);base64,[A-Za-z0-9+/=]+")
IMAGE_OMITTED = "[older image omitted by relay to keep the request small; re-view if needed]"
IMAGE_CACHE = OrderedDict()
IMAGE_CACHE_BYTES = 0
IMAGE_CACHE_LIMIT = 128 << 20
IMAGE_CACHE_LOCK = threading.Lock()
IMAGE_ESTIMATES = {1280: 143 << 10, 1024: 93 << 10, 768: 55 << 10, 640: 40 << 10}
CODEX_PATH_PREFIX = "/backend-api/codex"


def normalize_codex_path(path, enabled=True):
    """Accept clients that put /v1 or /backend-api/codex in their base_url.

    The relay already prepends the Codex prefix upstream, so those extra
    segments would otherwise produce /backend-api/codex/v1/... and 404.
    """
    if not enabled:
        return path
    parsed = urlsplit(path)
    original = parsed.path or "/"
    normalized = original
    while True:
        before = normalized
        if normalized == CODEX_PATH_PREFIX or normalized.startswith(CODEX_PATH_PREFIX + "/"):
            normalized = normalized[len(CODEX_PATH_PREFIX):] or "/"
        if normalized == "/v1" or normalized.startswith("/v1/"):
            normalized = normalized[3:] or "/"
        if normalized == before:
            break
    if normalized == original:
        return path
    return normalized + (("?" + parsed.query) if parsed.query else "")


# Classifier and framing adapted from lighthouser-agent and ballardmandy69;
# non-streaming handling and output coverage inspired by yyx0506 (MIT).
def is_denied(err):
    if not isinstance(err, dict):
        return False
    text = " ".join(str(err.get(k) or "").lower() for k in ("code", "type", "message"))
    return any(word in text for word in ("quota", "billing", "insufficient", "authentication", "unauthorized", "invalid_api_key"))


def is_overload(err):
    if not isinstance(err, dict) or is_denied(err):
        return False
    code, etype, msg = (str(err.get(k) or "").lower() for k in ("code", "type", "message"))
    return code in OVERLOAD_CODES or etype in OVERLOAD_CODES or "at capacity" in msg or "overloaded" in msg


class SSEFrames:
    """Frame multiline SSE data across chunks, including CR, LF and CRLF."""
    def __init__(self, max_bytes=None):
        self.max_bytes = max_bytes
        self.event_bytes = 0
        self.line_length = 0
        self.skipping = False
        self.skipped = 0
        self.line = bytearray()
        self.data = []
        self.after_cr = False

    def feed(self, chunk):
        for char in chunk:
            if self.after_cr:
                self.after_cr = False
                if char == 10:
                    continue
            if char in (10, 13):
                line = bytes(self.line)
                self.line.clear()
                self.after_cr = char == 13
                empty = self.line_length == 0
                self.line_length = 0
                if empty:
                    self.event_bytes = 0
                    self.skipping = False
                    if self.data:
                        payload = b"\n".join(self.data)
                        self.data.clear()
                        yield payload
                elif not self.skipping and line.startswith(b"data:"):
                    value = line[5:]
                    self.data.append(value[1:] if value.startswith(b" ") else value)
            else:
                self.line_length += 1
                self.event_bytes += 1
                if self.max_bytes is not None and self.event_bytes > self.max_bytes:
                    if not self.skipping:
                        self.skipped += 1
                    self.skipping = True
                    self.line.clear()
                    self.data.clear()
                if not self.skipping:
                    self.line.append(char)


class ResponseHeaders(dict):
    # Scheduling metadata is not an HTTP header and must never be forwarded.
    event_retry_after = 0.0


def retry_after(headers):
    normalized = {str(k).lower(): v for k, v in headers.items()}
    delays = [getattr(headers, "event_retry_after", 0.0)]
    for key, divisor in (("retry-after", 1), ("retry-after-ms", 1000)):
        value = normalized.get(key, "")
        try:
            delay = float(value) / divisor
        except (ValueError, TypeError, OverflowError):
            try:
                delay = email.utils.parsedate_to_datetime(value).timestamp() - time.time() if divisor == 1 and isinstance(value, str) else 0
            except (ValueError, TypeError, OverflowError):
                delay = 0
        if math.isfinite(delay):
            delays.append(max(0.0, min(delay, 86400.0)))
    return max(delays)


def event_details(payload):
    try:
        evt = json.loads(payload)
    except (ValueError, TypeError, RecursionError):
        return None, {}
    if not isinstance(evt, dict):
        return None, {}
    response = evt.get("response")
    response = response if isinstance(response, dict) else {}
    error = response.get("error") or evt.get("error")
    return evt.get("type"), error if isinstance(error, dict) else evt


def event_delay(error):
    headers = error.get("headers")
    return retry_after(headers) if isinstance(headers, dict) else 0.0


class InterruptibleReader(io.RawIOBase):
    """Poll socket reads below BufferedReader, where timeouts remain resumable."""
    def __init__(self, sock, watch, idle_timeout):
        self.sock, self.watch, self.idle_timeout = sock, watch, idle_timeout
        self.reference = sock.makefile('rb', buffering=0)

    def readable(self):
        return True

    def readinto(self, buffer):
        deadline = time.monotonic() + (self.watch.stream_idle_timeout or self.idle_timeout)
        while True:
            if self.watch.reason:
                raise OSError(self.watch.reason)
            if time.monotonic() >= deadline:
                raise TimeoutError('upstream idle timeout')
            try:
                return self.sock.recv_into(buffer)
            except socket.timeout:
                continue

    def close(self):
        self.reference.close()
        super().close()


class WatchedSocket:
    def __init__(self, sock, watch, timeout):
        self.sock, self.watch, self.timeout = sock, watch, timeout
        sock.settimeout(min(0.2, timeout))

    def makefile(self, mode, buffering=None):
        return io.BufferedReader(InterruptibleReader(self.sock, self.watch, self.timeout))

    def __getattr__(self, name):
        return getattr(self.sock, name)


class ConnectionWatch:
    """Cancel blocked I/O without replaying an ambiguously accepted POST."""
    def __init__(self, conn, cancelled, deadline):
        self.conn, self.cancelled, self.deadline = conn, cancelled, deadline
        self.sock = None
        self.committed = False
        self.stream_idle_timeout = None
        self.reason = None
        self.lock = threading.Lock()
        self.done = threading.Event()
        self.thread = threading.Thread(target=self.run, daemon=True)
        self.thread.start()

    def run(self):
        while not self.done.wait(0.05):
            with self.lock:
                if self.cancelled():
                    self.reason = "client closed"
                elif not self.committed and time.monotonic() >= self.deadline:
                    self.reason = "deadline"
                if not self.reason:
                    continue
                sock = self.sock or self.conn.sock
                if sock:
                    with contextlib.suppress(OSError):
                        sock.shutdown(socket.SHUT_RDWR)
                    return

    def commit(self):
        with self.lock:
            if self.reason:
                raise OSError(self.reason)
            self.committed = True

    def close(self):
        self.done.set()
        self.thread.join(timeout=0.2)


LOG_LOCK = threading.Lock()
LOG_SIZE = [0]
LOG_MAX = 8 * 1024 * 1024


def log(msg):
    line = f"{time.strftime('%Y-%m-%d %H:%M:%S')} {msg}"
    with LOG_LOCK:
        print(line, flush=True)
        if ARGS.log:
            try:
                if LOG_SIZE[0] > LOG_MAX:
                    os.replace(ARGS.log, ARGS.log + ".1")
                    LOG_SIZE[0] = 0
                with open(ARGS.log, "a", encoding="utf-8") as f:
                    f.write(line + "\n")
                LOG_SIZE[0] += len(line) + 1
            except OSError:
                pass


ARGS = None


def upstream_connection(timeout):
    host = ARGS.upstream_host
    port = ARGS.upstream_port
    if ARGS.proxy:
        phost, pport = ARGS.proxy
        conn = http.client.HTTPSConnection(phost, pport, timeout=timeout)
        conn.set_tunnel(host, port)
        return conn
    if ARGS.upstream_scheme == "http":
        return http.client.HTTPConnection(host, port, timeout=timeout)
    return http.client.HTTPSConnection(host, port, timeout=timeout)


def read_request_body(handler):
    te = (handler.headers.get("Transfer-Encoding") or "").lower()
    if "chunked" in te:
        chunks = []
        while True:
            line = handler.rfile.readline(65536)
            if not line:
                break
            size = int(line.split(b";")[0].strip() or b"0", 16)
            if size == 0:
                handler.rfile.readline(65536)
                break
            chunks.append(handler.rfile.read(size))
            handler.rfile.readline(65536)
        return b"".join(chunks)
    length = int(handler.headers.get("Content-Length") or 0)
    return handler.rfile.read(length) if length else b""


def forward_headers(handler):
    out = {}
    for k, v in handler.headers.items():
        if k.lower() in HOP_BY_HOP:
            continue
        out[k] = v
    out["Host"] = ARGS.upstream_host
    out["Accept-Encoding"] = "identity"
    return out


def image_settings(max_edge, quality):
    settings = [(max_edge, quality)]
    for edge, q in ((1024, 80), (768, 75), (640, 70)):
        if edge < max_edge or (edge == max_edge and q < quality):
            settings.append((edge, q))
    return settings


def cache_get(key):
    with IMAGE_CACHE_LOCK:
        data = IMAGE_CACHE.get(key)
        if data is None:
            return None
        IMAGE_CACHE.move_to_end(key)
        return data


def cache_put(key, data):
    global IMAGE_CACHE_BYTES
    with IMAGE_CACHE_LOCK:
        old = IMAGE_CACHE.pop(key, None)
        if old is not None:
            IMAGE_CACHE_BYTES -= len(old)
        IMAGE_CACHE[key] = data
        IMAGE_CACHE_BYTES += len(data)
        while IMAGE_CACHE_BYTES > IMAGE_CACHE_LIMIT and IMAGE_CACHE:
            _, old = IMAGE_CACHE.popitem(last=False)
            IMAGE_CACHE_BYTES -= len(old)


def jpeg_bytes(raw, max_edge, quality):
    if Image is None:
        return None
    key = (hashlib.sha256(raw).digest(), max_edge, quality)
    cached = cache_get(key)
    if cached is not None:
        return cached
    try:
        with Image.open(io.BytesIO(raw)) as im:
            if im.width * im.height > 40_000_000:
                return None
            im.load()
            resample = getattr(getattr(Image, "Resampling", Image), "LANCZOS")
            if max(im.size) > max_edge:
                im.thumbnail((max_edge, max_edge), resample)
            if im.mode in ("RGBA", "LA") or (im.mode == "P" and "transparency" in im.info):
                im = im.convert("RGBA")
                background = Image.new("RGB", im.size, (255, 255, 255))
                background.paste(im, mask=im.split()[-1])
                im = background
            else:
                im = im.convert("RGB")
            out = io.BytesIO()
            im.save(out, "JPEG", quality=quality, optimize=True)
            data = out.getvalue()
    except Exception:
        return None
    if len(data) >= len(raw) * 0.9:
        return None
    cache_put(key, data)
    return data


def image_part(value, historical, edge, quality, stats):
    url = value.get("image_url")
    if not isinstance(url, str) or not url.startswith("data:image/"):
        return value
    if historical:
        stats["dropped"] += 1
        stats["old_bytes"] += len(url) * 3 // 4
        stats["new_bytes"] += len(IMAGE_OMITTED)
        return {"type": "input_text", "text": IMAGE_OMITTED}
    match = IMAGE_DATA_URL.fullmatch(url)
    if not match:
        return value
    try:
        raw = base64.b64decode(url.split(",", 1)[1])
    except Exception:
        return value
    if len(raw) < stats["min_bytes"]:
        return value
    out = jpeg_bytes(raw, edge, quality)
    if out is None:
        return value
    stats["compressed"] += 1
    stats["old_bytes"] += len(raw)
    stats["new_bytes"] += len(out)
    value = dict(value)
    value["image_url"] = "data:image/jpeg;base64," + base64.b64encode(out).decode("ascii")
    return value


def rewrite_value(value, historical, edge, quality, stats, depth=0):
    if depth > 12:
        return value
    if isinstance(value, dict):
        if value.get("type") == "input_image":
            return image_part(value, historical, edge, quality, stats)
        for key, item in value.items():
            value[key] = rewrite_value(item, historical, edge, quality, stats, depth + 1)
        return value
    if isinstance(value, list):
        for index, item in enumerate(value):
            value[index] = rewrite_value(item, historical, edge, quality, stats, depth + 1)
        return value
    if not isinstance(value, str) or len(value) < 4096 or "data:image/" not in value:
        return value
    if value.lstrip()[:1] in ("[", "{"):
        try:
            parsed = json.loads(value)
        except ValueError:
            parsed = None
        if parsed is not None:
            parsed = rewrite_value(parsed, historical, edge, quality, stats, depth + 1)
            return json.dumps(parsed, ensure_ascii=False, separators=(",", ":"))
    def replace(match):
        if historical:
            stats["dropped"] += 1
            stats["old_bytes"] += len(match.group(0)) * 3 // 4
            stats["new_bytes"] += len(IMAGE_OMITTED)
            return IMAGE_OMITTED
        part = image_part({"type": "input_image", "image_url": match.group(0)},
                          False, edge, quality, stats)
        return part.get("image_url", match.group(0))
    return IMAGE_DATA_URL.sub(replace, value)


def count_images(value, depth=0):
    if depth > 12:
        return 0
    if isinstance(value, dict):
        url = value.get("image_url")
        if value.get("type") == "input_image" and isinstance(url, str) and url.startswith("data:image/"):
            return 1
        return sum(count_images(item, depth + 1) for item in value.values())
    if isinstance(value, list):
        return sum(count_images(item, depth + 1) for item in value)
    if not isinstance(value, str) or "data:image/" not in value:
        return 0
    if value.startswith("data:image/"):
        return 1
    if len(value) > 4096 and value.lstrip()[:1] in ("[", "{"):
        try:
            return count_images(json.loads(value), depth + 1)
        except ValueError:
            pass
    return len(IMAGE_DATA_URL.findall(value))


def last_user_index(items):
    last = 0
    for index, item in enumerate(items):
        if isinstance(item, dict) and item.get("type") == "message" and item.get("role") == "user":
            last = index
    return last


def decode_body(encoding, body):
    try:
        if encoding in ("", "identity"):
            return body
        if encoding == "gzip":
            return gzip.decompress(body)
        if encoding == "deflate":
            return zlib.decompress(body)
        if encoding == "zstd":
            try:
                from compression import zstd
                return zstd.decompress(body)
            except Exception:
                import zstandard
                return zstandard.ZstdDecompressor().decompress(body, max_output_size=64 << 20)
    except Exception:
        return None
    return None


def encode_body(encoding, raw):
    try:
        if encoding in ("", "identity"):
            return raw
        if encoding == "gzip":
            return gzip.compress(raw, compresslevel=6)
        if encoding == "deflate":
            return zlib.compress(raw, 6)
        if encoding == "zstd":
            try:
                from compression import zstd
                return zstd.compress(raw)
            except Exception:
                import zstandard
                return zstandard.ZstdCompressor().compress(raw)
    except Exception:
        return None
    return None


def rewrite_request_body(body, encoding, budget, max_edge=1280, quality=85, min_bytes=65536):
    if budget <= 0 or not body:
        return body, None
    raw = decode_body(encoding, body)
    if raw is None:
        return body, None
    try:
        doc = json.loads(raw)
    except (ValueError, TypeError):
        return body, None
    if not isinstance(doc, dict):
        return body, None
    items = doc.get("input")
    if not isinstance(items, list):
        return body, None
    if not count_images(items):
        return body, None
    settings = image_settings(max_edge, quality)
    current_images = count_images(items[last_user_index(items):])
    start = 0
    if current_images and Image is not None:
        per_image = budget // current_images
        for index, (edge, _) in enumerate(settings):
            if IMAGE_ESTIMATES.get(edge, 1 << 20) <= per_image or index == len(settings) - 1:
                start = index
                break
    stats = None
    new_raw = raw
    for index in range(start, len(settings)):
        edge, q = settings[index]
        candidate = json.loads(raw)
        items = candidate.get("input")
        cut = last_user_index(items)
        stats = {"dropped": 0, "compressed": 0, "old_bytes": 0, "new_bytes": 0,
                 "min_bytes": min_bytes, "edge": edge, "quality": q}
        for position, item in enumerate(items):
            items[position] = rewrite_value(item, position < cut, edge, q, stats)
        new_raw = json.dumps(candidate, ensure_ascii=False, separators=(",", ":")).encode()
        if stats["new_bytes"] <= budget or index == len(settings) - 1:
            break
    if stats is None:
        return body, None
    stats["active"] = bool(stats["dropped"] or stats["compressed"])
    if not stats["active"]:
        return body, stats
    new_body = encode_body(encoding, new_raw)
    if new_body is None or len(new_body) >= len(body):
        stats["active"] = False
        return body, stats
    stats["before"] = len(body)
    stats["after"] = len(new_body)
    return new_body, stats


def classify_event(payload):
    """Only known empty setup events may be buffered; unknown output commits."""
    try:
        evt = json.loads(payload)
    except (ValueError, TypeError):
        return "commit", "unknown event"
    if not isinstance(evt, dict):
        return "commit", "unknown event"
    kind = evt.get("type")
    response = evt.get("response")
    response = response if isinstance(response, dict) else {}
    err = response.get("error") or evt.get("error")
    if kind in ("error", "response.error", "response.failed"):
        err = err if isinstance(err, dict) else evt
        return ("retry", "overload") if is_overload(err) else ("commit", "error event")
    if kind in ("response.created", "response.in_progress", "response.queued", "response.metadata", "ping"):
        return ("commit", "lifecycle output") if response.get("output") else (None, None)
    item = evt.get("item")
    if (kind == "response.output_item.added" and isinstance(item, dict)
            and item.get("type") == "message" and item.get("role") == "assistant"
            and not item.get("content")):
        return None, None
    if kind == "response.output_item.added" and isinstance(item, dict) and item.get("type") == "reasoning":
        return None, None
    if kind in ("response.content_part.added", "response.reasoning_summary_part.added"):
        return None, None
    return "commit", "output event"


def attempt(path, headers, body, timeout, commit_by, cancelled=lambda: False,
            stream_idle_timeout=None):
    """Preserve response bytes; retry explicit refusals or pre-send connect errors."""
    conn = upstream_connection(min(timeout, max(0.05, commit_by - time.monotonic())))
    watch = ConnectionWatch(conn, cancelled, commit_by)
    retained = False
    resp = None
    try:
        try:
            conn.connect()
        except (OSError, http.client.HTTPException) as exc:
            return "retry", 0, {}, b"", None, "connect error: " + type(exc).__name__
        watch.sock = conn.sock
        conn.request("POST", path, body=body, headers=headers)
        conn.sock = WatchedSocket(conn.sock, watch, timeout)
        resp = conn.getresponse()
        response_headers = ResponseHeaders(resp.getheaders())
        if resp.status != 200:
            data = resp.read()
            try:
                doc = json.loads(data)
                error = doc.get("error", doc) if isinstance(doc, dict) else {}
            except ValueError:
                error = {}
            mode = "retry" if resp.status in (429, 500, 502, 503, 504) and not is_denied(error) else "passthrough"
            return mode, resp.status, response_headers, data, None, "http " + str(resp.status)
        ctype = resp.getheader("Content-Type", "").lower()
        encoding = resp.getheader("Content-Encoding", "identity").lower()
        if (ctype and "text/event-stream" not in ctype) or encoding not in ("", "identity"):
            # No SSE inspection of JSON, binary, or compressed bodies. An empty
            # content-type is treated as SSE: the upstream sends that on dropped
            # streams and we need to see the events to decide on replay.
            watch.commit()
            conn._relay_watch = watch
            retained = True
            return "stream", 200, response_headers, b"", conn, resp
        watch.stream_idle_timeout = stream_idle_timeout
        prelude = bytearray()
        prelude_limit = getattr(ARGS, "prelude_limit", 1048576)
        parser = SSEFrames(max_bytes=prelude_limit)
        while True:
            chunk = resp.read1(min(65536, prelude_limit - len(prelude)))
            if not chunk:
                # Empty stream before any model output: the upstream accepted the
                # request then dropped it (observed overload behavior). Nothing was
                # sent to the client yet, so replaying is safe.
                return "retry", 502, {"Content-Type": "text/plain"}, b"", None, "early EOF"
            prelude.extend(chunk)
            for payload in parser.feed(chunk):
                if not payload:
                    continue
                verdict, info = classify_event(payload)
                if verdict == "retry":
                    _, error = event_details(payload)
                    response_headers.event_retry_after = event_delay(error)
                    return "retry", 200, response_headers, bytes(prelude), None, info
                if verdict == "commit":
                    break
            else:
                verdict = None
            if verdict == "commit" or len(prelude) >= prelude_limit:
                conn._relay_prelude_cap_hit = verdict != "commit"
                # The decision was made here; carry it into forwarding so the
                # log can still report terminal events for header-less streams.
                conn._relay_inspect_sse = True
                watch.commit()
                conn._relay_watch = watch
                retained = True
                return "stream", 200, response_headers, bytes(prelude), conn, resp
    except (OSError, ValueError, http.client.HTTPException) as exc:
        reason = watch.reason or ("upstream idle timeout" if isinstance(exc, TimeoutError) else "transport interrupted")
        status = 504 if reason in ("deadline", "upstream idle timeout") or time.monotonic() >= commit_by else 502
        return "passthrough", status, {"Content-Type": "text/plain"}, b"relay: upstream interrupted; request not replayed\n", None, reason
    finally:
        if not retained:
            watch.close()
            if resp is not None:
                resp.close()
            conn.close()


def analyze(handler, body):
    """One-line size breakdown of a /responses body. Sizes only, no content."""
    if len(body) > 64 << 20:
        return f" | analyze-skipped({len(body)}B too large)"
    enc = (handler.headers.get("Content-Encoding") or "").lower()
    try:
        if enc in ("", "identity"):
            raw = body
        elif enc == "gzip":
            raw = gzip.decompress(body)
        elif enc == "deflate":
            raw = zlib.decompress(body)
        elif enc == "zstd":
            try:
                from compression import zstd
                raw = zstd.decompress(body)
            except Exception:
                import zstandard
                raw = zstandard.ZstdDecompressor().decompress(body, max_output_size=64 << 20)
        else:
            return f" enc={enc} analysis-skipped"
        doc = json.loads(raw)
    except Exception as exc:  # noqa: BLE001
        return f" analyze-failed({exc.__class__.__name__})"
    if not isinstance(doc, dict):
        return " analyze-skipped(non-object-json)"

    parts = []
    if doc.get("model"):
        parts.append(f"model={doc['model']}")
    _r = doc.get("reasoning") or {}
    if isinstance(_r, dict) and _r.get("effort"):
        parts.append(f"effort={_r['effort']}")
    if doc.get("service_tier"):
        parts.append(f"tier={doc['service_tier']}")
    if isinstance(doc.get("instructions"), str):
        parts.append(f"instructions={len(doc['instructions'])}c")
    tools = doc.get("tools") or []
    if tools:
        tb = len(json.dumps(tools, ensure_ascii=False).encode())
        parts.append(f"tools={tb}B/{len(tools)}")
    items = doc.get("input") or []
    if isinstance(items, list):
        by = {}
        for it in items:
            if not isinstance(it, dict):
                b = len(json.dumps(it, ensure_ascii=False).encode())
                by["?"] = by.get("?", 0) + b
                continue
            role = it.get("type") or "?"
            if role == "message":
                role = "msg:" + (it.get("role") or "?")
            b = len(json.dumps(it, ensure_ascii=False).encode())
            by[role] = by.get(role, 0) + b
        top = ",".join(f"{k}={v}" for k, v in sorted(by.items(), key=lambda kv: -kv[1])[:4])
        parts.append(f"input={len(json.dumps(items, ensure_ascii=False).encode())}B/{len(items)}it({top})")
    if doc.get("prompt_cache_key"):
        parts.append("cache_key=yes")
    return " | " + (" ".join(parts) if parts else "empty")


class LocalRelayServer(ThreadingHTTPServer):
    def server_bind(self):
        # HTTPServer.server_bind performs reverse DNS before listen(). That can
        # block indefinitely on macOS even though this server is loopback-only.
        socketserver.TCPServer.server_bind(self)
        self.server_name, self.server_port = self.socket.getsockname()[:2]


class Handler(BaseHTTPRequestHandler):
    protocol_version = "HTTP/1.1"

    def log_message(self, fmt, *args):  # silence default stderr logging
        pass

    def _proxy(self):
        # A nonce signed by the installer's local key proves a listener knows
        # that key without sending the key or any Codex credentials to it.
        parsed = urlsplit(self.path)
        if (self.command == "GET" and parsed.path.rstrip("/").endswith("/responses")
                and self.headers.get("Upgrade", "").lower() == "websocket"):
            # Built-in openai tries WebSocket first. Explicitly decline the
            # upgrade so Codex falls back to HTTP/SSE; never proxy credentials
            # or attempt to buffer a persistent WebSocket as an HTTP response.
            self._send_simple(426, {"Content-Type": "text/plain"},
                              b"relay: WebSocket unavailable; use HTTP/SSE\n")
            return
        if self.command == "GET" and parsed.path == "/__codex_overload_health":
            nonce = parse_qs(parsed.query).get("nonce", [""])[0]
            if ARGS.identity_key and len(nonce) == 64 and all(c in "0123456789abcdef" for c in nonce):
                proof = nonce + ":" + ARGS.relay_digest
                signature = hmac.new(ARGS.identity_key, proof.encode("ascii"), hashlib.sha256).hexdigest()
                self._send_simple(200, {"Content-Type": "text/plain"}, (ARGS.relay_digest + ":" + signature).encode("ascii"))
            else:
                self._send_simple(404, {"Content-Type": "text/plain"}, b"not found\n")
            return
        cport = self.client_address[1]
        path = normalize_codex_path(
            self.path,
            ARGS.upstream_prefix.rstrip("/").endswith(CODEX_PATH_PREFIX),
        )
        if path != self.path:
            log(f"[{cport}] path normalized {self.path} -> {path}")
        upstream_path = ARGS.upstream_prefix + path
        body = read_request_body(self)
        headers = forward_headers(self)

        is_responses = self.command == "POST" and path.split("?")[0].endswith("/responses")
        if not is_responses:
            self._passthrough(upstream_path, headers, body)
            return
        if getattr(ARGS, "image_budget", 0):
            encoding = (self.headers.get("Content-Encoding") or "").lower()
            body, image_stats = rewrite_request_body(
                body, encoding, ARGS.image_budget,
                getattr(ARGS, "image_max_edge", 1280),
                getattr(ARGS, "image_quality", 85),
                getattr(ARGS, "image_min_bytes", 65536),
            )
            if image_stats and image_stats.get("active"):
                pillow = "yes" if Image is not None else "no"
                log(f"[{cport}] image_budget dropped={image_stats['dropped']} "
                    f"compressed={image_stats['compressed']} "
                    f"{image_stats['old_bytes']}B->{image_stats['new_bytes']}B "
                    f"body={image_stats['before']}B->{image_stats['after']}B "
                    f"edge={image_stats['edge']} q={image_stats['quality']} pillow={pillow}")
        log(f"[{cport}] {self.command} {path} ({len(body)}B){analyze(self, body)}")
        deadline = time.monotonic() + ARGS.total_budget
        attempt_no = 0
        last = None
        while True:
            if self._client_gone():
                # Codex cancelled the turn or exited; stop burning upstream quota.
                log(f"[{cport}] abandoning retries after {attempt_no} attempts (client gone)")
                return
            if time.monotonic() >= deadline:
                log(f"[{cport}] giving up after {attempt_no} attempts")
                if last:
                    self._retry_failure(*last)
                else:
                    self._send_simple(504, {"Content-Type": "text/plain"}, b"relay: retry deadline reached\n")
                return
            attempt_no += 1
            mode, status, resp_headers, prelude, conn, resp = attempt(
                upstream_path, headers, body, ARGS.timeout,
                min(deadline, time.monotonic() + ARGS.commit_deadline), self._client_gone,
                stream_idle_timeout=getattr(ARGS, "stream_idle_timeout", None),
            )
            if mode == "stream":
                if getattr(conn, "_relay_prelude_cap_hit", False):
                    log(f"[{cport}] prelude_cap_hit limit={len(prelude)}B; committing without replay")
                log(f"[{cport}] attempt {attempt_no}: ok, streaming")
                self._stream_back(resp_headers, prelude, conn, resp)
                return
            if mode == "passthrough":
                log(f"[{cport}] attempt {attempt_no}: upstream {status}, passthrough ({resp})")
                self._send_simple(status, resp_headers, prelude)
                return
            last = (status, resp_headers, prelude)
            log(f"[{cport}] attempt {attempt_no}: retryable ({resp}) retry_after={retry_after(resp_headers):g}s")
            if attempt_no >= ARGS.max_attempts or time.monotonic() >= deadline:
                log(f"[{cport}] giving up after {attempt_no} attempts")
                self._retry_failure(*last)
                return
            delay = min(ARGS.backoff_max, ARGS.backoff_base * (1.6 ** (attempt_no - 1)))
            delay = max(delay * random.uniform(0.7, 1.3),
                        min(retry_after(resp_headers), getattr(ARGS, "retry_after_cap", 30.0)))
            end = min(deadline, time.monotonic() + delay)
            while time.monotonic() < end:
                if self._client_gone():
                    log(f"[{cport}] abandoning retries after {attempt_no} attempts (client gone)")
                    return
                time.sleep(min(0.1, max(0, end - time.monotonic())))

    def _retry_failure(self, status, headers, body):
        if status:
            self._send_simple(status, headers, body)
        else:
            self._send_simple(503, {"Content-Type": "text/plain"}, b"relay: upstream unavailable\n")

    def _client_gone(self):
        """True when the Codex side has closed its end of the socket."""
        try:
            readable, _, _ = select.select([self.connection], [], [], 0)
            if not readable:
                return False
            return self.connection.recv(1, socket.MSG_PEEK) == b""
        except (OSError, ValueError):
            return True

    def _passthrough(self, path, headers, body):
        started = time.time()
        conn = upstream_connection(ARGS.timeout)
        try:
            conn.request(self.command, path, body=body or None, headers=headers)
            resp = conn.getresponse()
            data = resp.read()
            self._send_simple(resp.status, dict(resp.getheaders()), data)
            log(f"[{self.client_address[1]}] {self.command} {path} -> {resp.status} "
                f"{len(data)}B in {time.time() - started:.1f}s")
        except Exception as exc:  # noqa: BLE001
            log(f"[{self.client_address[1]}] {self.command} {path} -> error {exc!r}")
            self._send_simple(502, {"Content-Type": "text/plain"}, f"relay: {exc}\n".encode())
        finally:
            conn.close()

    def _stream_back(self, resp_headers, prelude, conn, resp):
        # Once committed, preserve all bytes and close even if header delivery fails.
        started = time.monotonic()
        forwarded = 0
        outcome = "eof"
        terminal = "none"
        parser = SSEFrames(max_bytes=262144)
        error_code = "none"
        retry_delay = 0.0
        # Reuse the decision made before committing instead of re-reading the
        # headers: an empty Content-Type can still carry SSE (x-rush, PR #11).
        inspect_sse = bool(getattr(conn, "_relay_inspect_sse", False))

        def observe(chunk):
            nonlocal terminal, error_code, retry_delay
            if inspect_sse:
                for payload in parser.feed(chunk):
                    kind, error = event_details(payload)
                    if kind in ("response.completed", "response.failed", "response.incomplete",
                                "response.error", "error"):
                        terminal = kind
                        code = error.get("code")
                        error_code = ("none" if kind == "response.completed" else
                                      code if isinstance(code, str) and code in OVERLOAD_CODES else "other")
                        retry_delay = event_delay(error)
        try:
            self.send_response(200)
            ctype = next((v for k, v in resp_headers.items() if k.lower() == "content-type"), "text/event-stream")
            self.send_header("Content-Type", ctype)
            for key, value in resp_headers.items():
                if key.lower() not in HOP_BY_HOP | {"content-type", "cache-control"}:
                    self.send_header(key, value)
            self.send_header("Cache-Control", "no-cache")
            self.send_header("Connection", "close")
            self.end_headers()
            self.close_connection = True
            self.wfile.write(prelude)
            self.wfile.flush()
            forwarded += len(prelude)
            observe(prelude)
            while True:
                chunk = resp.read1(65536) if hasattr(resp, "read1") else resp.read(65536)
                if not chunk:
                    break
                self.wfile.write(chunk)
                self.wfile.flush()
                forwarded += len(chunk)
                observe(chunk)
        except (OSError, http.client.HTTPException) as exc:
            outcome = "upstream idle timeout" if isinstance(exc, TimeoutError) else "transport interrupted"
        finally:
            watch = getattr(conn, "_relay_watch", None)
            if watch and watch.reason:
                outcome = watch.reason
            cport = getattr(self, "client_address", (None, "?"))[1]
            log(f"[{cport}] stream ended: {outcome}; terminal={terminal}; "
                f"forwarded={forwarded}B; elapsed={time.monotonic() - started:.1f}s; "
                f"code={error_code}; retry_after={retry_delay:g}s; skipped_events={parser.skipped}; not replayed")
            if watch:
                watch.close()
            if hasattr(resp, 'close'):
                resp.close()
            conn.close()

    def _send_simple(self, status, headers, data):
        self.send_response(status)
        for k, v in headers.items():
            if k.lower() in HOP_BY_HOP:
                continue
            self.send_header(k, v)
        self.send_header("Content-Length", str(len(data)))
        self.send_header("Connection", "close")
        self.end_headers()
        self.close_connection = True
        try:
            self.wfile.write(data)
        except (BrokenPipeError, ConnectionResetError):
            pass

    do_GET = _proxy
    do_POST = _proxy
    do_PUT = _proxy
    do_DELETE = _proxy
    do_PATCH = _proxy


def parse_upstream(value):
    scheme = "https"
    if value.startswith("http://"):
        scheme, value = "http", value[len("http://"):]
    elif value.startswith("https://"):
        value = value[len("https://"):]
    hostport, _, path = value.partition("/")
    host, _, port = hostport.partition(":")
    port = int(port) if port else (80 if scheme == "http" else 443)
    prefix = "/" + path.strip("/") if path.strip("/") else ""
    return scheme, host, port, prefix


def positive_seconds(value):
    seconds = float(value)
    if not math.isfinite(seconds) or seconds <= 0:
        raise argparse.ArgumentTypeError("must be a finite positive number of seconds")
    return seconds


def main():
    global ARGS
    p = argparse.ArgumentParser()
    p.add_argument("--port", type=int, default=8787)
    p.add_argument("--upstream", default="chatgpt.com/backend-api/codex")
    p.add_argument("--proxy", default="", help="e.g. http://127.0.0.1:7897")
    p.add_argument("--max-attempts", type=int, default=30)
    p.add_argument("--total-budget", type=float, default=300.0)
    p.add_argument("--backoff-base", type=float, default=1.0)
    p.add_argument("--backoff-max", type=float, default=8.0)
    p.add_argument("--retry-after-cap", type=positive_seconds, default=30.0,
                   help="cap an embedded Retry-After hint before the next attempt "
                        "(default: 30 seconds; the upstream has sent 319-369s hints)")
    p.add_argument("--commit-deadline", type=float, default=120.0,
                   help="max seconds to hold the stream head while deciding to retry")
    p.add_argument("--prelude-limit", type=int, default=1048576,
                   help="maximum buffered SSE head in bytes before conservative commit (default: 1 MiB)")
    p.add_argument("--image-budget", type=int, default=0,
                   help="opt-in: shrink /responses images to this many bytes (0 disables); "
                        "historical images become text markers, current-turn images become JPEG")
    p.add_argument("--image-max-edge", type=int, default=1280,
                   help="longest edge in pixels when recompressing current-turn images (default: 1280)")
    p.add_argument("--image-quality", type=int, default=85,
                   help="JPEG quality for current-turn images (default: 85)")
    p.add_argument("--image-min-bytes", type=int, default=65536,
                   help="leave raw images smaller than this untouched (default: 64 KiB)")
    p.add_argument("--timeout", type=float, default=600.0)
    p.add_argument("--stream-idle-timeout", type=positive_seconds, default=None,
                   help="max seconds without upstream bytes in an SSE response (default: --timeout); "
                        "closes stalled streams without replaying the POST")
    p.add_argument("--log", default="")
    p.add_argument("--identity-file", default="", help="local key for installer readiness verification")
    ARGS = p.parse_args()
    if not 1 <= ARGS.prelude_limit <= 16 * 1024 * 1024:
        p.error("--prelude-limit must be 1..16777216 bytes")
    if ARGS.image_budget < 0:
        p.error("--image-budget must be >= 0")
    if not 256 <= ARGS.image_max_edge <= 4096:
        p.error("--image-max-edge must be 256..4096 pixels")
    if not 40 <= ARGS.image_quality <= 95:
        p.error("--image-quality must be 40..95")
    if not 0 <= ARGS.image_min_bytes <= 8 * 1024 * 1024:
        p.error("--image-min-bytes must be 0..8388608 bytes")
    ARGS.identity_key = b""
    with open(__file__, "rb") as f:
        ARGS.relay_digest = hashlib.sha256(f.read()).hexdigest()
    if ARGS.identity_file:
        with open(ARGS.identity_file, "rb") as f:
            ARGS.identity_key = f.read()
        if len(ARGS.identity_key) != 32:
            p.error("invalid relay identity key")

    if ARGS.log and os.path.exists(ARGS.log):
        try:
            LOG_SIZE[0] = os.path.getsize(ARGS.log)
        except OSError:
            LOG_SIZE[0] = 0
    ARGS.upstream_scheme, ARGS.upstream_host, ARGS.upstream_port, ARGS.upstream_prefix = (
        parse_upstream(ARGS.upstream)
    )
    if ARGS.proxy:
        host, _, port = ARGS.proxy.replace("http://", "").partition(":")
        ARGS.proxy = (host, int(port or 80))

    srv = LocalRelayServer(("127.0.0.1", ARGS.port), Handler)
    log(f"relay listening on 127.0.0.1:{ARGS.port} -> {ARGS.upstream_scheme}://{ARGS.upstream} via {ARGS.proxy}")
    srv.daemon_threads = True
    try:
        srv.serve_forever()
    except KeyboardInterrupt:
        pass


if __name__ == "__main__":
    sys.exit(main())
