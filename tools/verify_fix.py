"""Offline end-to-end proof that this relay fixes the silent-drop capacity failure.

Runs the real relay against a local fake upstream that reproduces the observed
upstream behaviour (HTTP 200, empty Content-Type, placeholder-only prelude, then
an embedded overload event or a silent close, with a 319s Retry-After hint) and
asserts the relay retries before output and delivers the good stream. Also checks
that /v1 paths are normalized for a Codex upstream and that --image-budget
replaces historical images with text markers. No account, network, or Codex
install is required.

Usage:
    python tools/verify_fix.py            # offline end-to-end proof
    python tools/verify_fix.py --installed  # also report local install wiring

Exit code 0 and a final "VERIFY: PASS" line mean the fix is proven on this checkout.
"""
import argparse
import http.client
import json
import os
import socket
import subprocess
import sys
import tempfile
import threading
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]


def event(value):
    return b"data: " + json.dumps(value).encode() + b"\n\n"


PLACEHOLDERS = (
    event({"type": "response.created", "response": {"output": []}})
    + event({"type": "response.output_item.added",
             "item": {"type": "message", "role": "assistant", "content": []}})
    + event({"type": "response.output_item.added", "item": {"type": "reasoning"}})
    + event({"type": "response.content_part.added"})
    + event({"type": "response.reasoning_summary_part.added"})
)
OVERLOAD = event({"type": "error",
                  "error": {"code": "server_is_overloaded",
                            "headers": {"retry-after": "319"}}})
GOOD = (event({"type": "response.output_text.delta", "delta": "PONG"})
        + event({"type": "response.completed", "response": {"status": "completed"}}))


class FakeUpstream(BaseHTTPRequestHandler):
    queued = []
    calls = 0
    paths = []
    bodies = []

    def log_message(self, *args):
        pass

    def _record(self):
        type(self).paths.append(self.path)
        length = int(self.headers.get("Content-Length", 0))
        body = self.rfile.read(length) if length else b""
        type(self).bodies.append(body)
        return body

    def do_POST(self):
        self._record()
        type(self).calls += 1
        mode, ctype, payload = type(self).queued.pop(0)
        self.send_response(200)
        self.send_header("Content-Type", ctype)
        if mode == "eof":
            # Headers + placeholder prelude, then close with no body length:
            # the silent drop observed on real traffic.
            self.end_headers()
            self.wfile.write(payload)
            self.close_connection = True
            return
        self.send_header("Content-Length", str(len(payload)))
        self.end_headers()
        self.wfile.write(payload)

    def do_GET(self):
        self._record()
        type(self).calls += 1
        payload = b'{"data":[]}'
        self.send_response(200)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(payload)))
        self.end_headers()
        self.wfile.write(payload)


def free_port():
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        return s.getsockname()[1]


def wait_listening(port, timeout=10):
    end = time.monotonic() + timeout
    while time.monotonic() < end:
        try:
            with socket.create_connection(("127.0.0.1", port), timeout=0.5):
                return True
        except OSError:
            time.sleep(0.05)
    return False


def send_request(port, method, path, payload=None):
    conn = http.client.HTTPConnection("127.0.0.1", port, timeout=30)
    try:
        body = None
        headers = {}
        if payload is not None:
            body = payload if isinstance(payload, bytes) else json.dumps(payload).encode()
            headers["Content-Type"] = "application/json"
        conn.request(method, path, body=body, headers=headers)
        resp = conn.getresponse()
        return resp.status, resp.read()
    finally:
        conn.close()


def run_scenario(name, queued, expect_calls, expect_body, max_elapsed=None,
                 method="POST", request_path="/responses", request_body=None,
                 upstream_suffix="", relay_args=(), inspect=None):
    FakeUpstream.queued = list(queued)
    FakeUpstream.calls = 0
    FakeUpstream.paths = []
    FakeUpstream.bodies = []
    up_port, relay_port = free_port(), free_port()
    upstream = ThreadingHTTPServer(("127.0.0.1", up_port), FakeUpstream)
    thread = threading.Thread(target=upstream.serve_forever, daemon=True)
    thread.start()
    log = tempfile.NamedTemporaryFile(prefix="verify-relay-", suffix=".log", delete=False)
    log.close()
    cmd = [sys.executable, str(ROOT / "relay" / "relay.py"),
           "--port", str(relay_port),
           "--upstream", "http://127.0.0.1:%d%s" % (up_port, upstream_suffix),
           "--max-attempts", "5", "--backoff-base", "0.05", "--backoff-max", "0.2",
           "--retry-after-cap", "0.2", "--total-budget", "30", "--commit-deadline", "10",
           "--log", log.name] + list(relay_args)
    proc = subprocess.Popen(cmd, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    started = time.monotonic()
    try:
        if not wait_listening(relay_port):
            return False, "relay did not start"
        payload = {"input": []} if request_body is None else request_body
        status, body = send_request(relay_port, method, request_path, payload)
        elapsed = time.monotonic() - started
        problems = []
        if status != 200:
            problems.append("status=%s" % status)
        if body != expect_body:
            problems.append("body mismatch")
        if FakeUpstream.calls != expect_calls:
            problems.append("upstream calls=%d expected=%d" % (FakeUpstream.calls, expect_calls))
        if max_elapsed is not None and elapsed > max_elapsed:
            problems.append("elapsed=%.1fs exceeds %.1fs (Retry-After not capped?)" % (elapsed, max_elapsed))
        if inspect is not None:
            problems.extend(inspect(FakeUpstream.paths, FakeUpstream.bodies))
        ok = not problems
        print("VERIFY scenario=%s result=%s calls=%d elapsed=%.2fs%s"
              % (name, "PASS" if ok else "FAIL", FakeUpstream.calls, elapsed,
                 "" if ok else " problems=" + ";".join(problems)))
        return ok, ";".join(problems)
    finally:
        proc.terminate()
        try:
            proc.wait(timeout=5)
        except subprocess.TimeoutExpired:
            proc.kill()
        upstream.shutdown()
        upstream.server_close()
        thread.join(timeout=5)
        try:
            os.unlink(log.name)
        except OSError:
            pass


def report_installed():
    home = Path(os.environ.get("CODEX_HOME", Path.home() / ".codex"))
    config = home / "config.toml"
    if not config.exists():
        print("VERIFY installed=absent note=no config.toml at %s" % config)
        return
    text = config.read_text(encoding="utf-8", errors="replace")
    base = ""
    for line in text.splitlines():
        if line.strip().startswith("openai_base_url"):
            base = line.split("=", 1)[1].strip().strip('"')
    print("VERIFY installed=config openai_base_url=%s" % (base or "(unset)"))
    if base:
        hostport = base.split("//", 1)[-1].split("/", 1)[0]
        host, _, port = hostport.partition(":")
        try:
            with socket.create_connection((host, int(port or 80)), timeout=2):
                print("VERIFY installed=listener reachable %s" % hostport)
        except OSError as exc:
            print("VERIFY installed=listener unreachable %s (%s)" % (hostport, exc))


def historical_image_body():
    image = "data:image/png;base64," + "A" * 80000
    return {"input": [
        {"type": "message", "role": "user", "content": [
            {"type": "input_image", "image_url": image}]},
        {"type": "message", "role": "user", "content": [
            {"type": "input_text", "text": "now"}]},
    ]}


def check_models_path(paths, bodies):
    expected = "/backend-api/codex/models"
    if paths != [expected]:
        return ["upstream path=%r expected=%r" % (paths, expected)]
    return []


def check_image_rewrite(paths, bodies):
    problems = []
    if len(bodies) != 1:
        return ["upstream bodies=%d expected=1" % len(bodies)]
    if b"older image omitted" not in bodies[0]:
        problems.append("historical image was not replaced")
    if b'"now"' not in bodies[0]:
        problems.append("current text was lost")
    if b"A" * 1000 in bodies[0]:
        problems.append("historical image bytes still present")
    return problems


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--installed", action="store_true",
                        help="also report local Codex config/listener wiring (informational)")
    args = parser.parse_args()

    results = []
    results.append(run_scenario(
        "hidden-overload-and-silent-eof-retried",
        [("full", "", PLACEHOLDERS + OVERLOAD),
         ("eof", "", PLACEHOLDERS),
         ("full", "text/event-stream", GOOD)],
        expect_calls=3, expect_body=GOOD, max_elapsed=5))
    results.append(run_scenario(
        "post-commit-drop-not-replayed",
        [("eof", "text/event-stream", event({"type": "response.output_text.delta", "delta": "part"}))],
        expect_calls=1,
        expect_body=event({"type": "response.output_text.delta", "delta": "part"})))
    results.append(run_scenario(
        "json-passthrough-untouched",
        [("full", "application/json", b'{"ok":true}')],
        expect_calls=1, expect_body=b'{"ok":true}'))
    results.append(run_scenario(
        "codex-v1-path-normalized",
        [],
        expect_calls=1, expect_body=b'{"data":[]}',
        method="GET", request_path="/v1/models",
        upstream_suffix="/backend-api/codex",
        inspect=check_models_path))
    results.append(run_scenario(
        "historical-image-replaced",
        [("full", "application/json", b'{"ok":true}')],
        expect_calls=1, expect_body=b'{"ok":true}',
        request_body=historical_image_body(),
        relay_args=("--image-budget", "1048576"),
        inspect=check_image_rewrite))

    if args.installed:
        report_installed()

    ok = all(r[0] for r in results)
    print("VERIFY: %s" % ("PASS" if ok else "FAIL"))
    if not ok:
        print("VERIFY next-step=read docs/fix-runbook.zh-CN.md or AGENTS.md troubleshooting; "
              "do not edit credentials or session databases")
    return 0 if ok else 1


if __name__ == "__main__":
    sys.exit(main())