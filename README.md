<br>

<h1 align="center">Codex “Selected model is at capacity”</h1>

<p align="center"><strong>The error is not what it says. Someone else already fixed most of it. This is the part that still broke for me.</strong></p>

<p align="center">A local relay that retries a capacity refusal <em>before</em> output begins — including HTTP 200 silent drops with an empty <code>Content-Type</code>, placeholder-only preludes, early EOF, and 319–369 s <code>Retry-After</code> hints.</p>

<p align="center"><sub>Local only &nbsp; / &nbsp; Python 3.9+ &nbsp; / &nbsp; stdlib only &nbsp; / &nbsp; Windows · macOS · Linux &nbsp; / &nbsp; MIT</sub></p>  <p align="center"><a href="LICENSE"><img alt="License: MIT" src="https://img.shields.io/badge/license-MIT-blue.svg"></a> <img alt="Python 3.9+" src="https://img.shields.io/badge/python-3.9%2B-blue.svg"> <a href="https://github.com/ezydong924/codex-at-capacity-fix/stargazers"><img alt="GitHub stars" src="https://img.shields.io/github/stars/ezydong924/codex-at-capacity-fix.svg"></a></p>


<p align="center"><a href="#the-short-version">Short version</a> · <a href="#the-error-in-one-paragraph">What the error is</a> · <a href="#the-debt-newbeem4ns-relay">The debt</a> · <a href="#the-part-that-still-failed-for-me">What still failed</a> · <a href="#upstream-vs-this-build">Benchmark</a> · <a href="#install">Install</a> · <a href="#if-it-still-fails">Troubleshooting</a> · <a href="AGENTS.md">AI runbook</a> · <a href="docs/fix-runbook.zh-CN.md">中文手册</a></p>

<p align="center"><a href="README.zh-CN.md">简体中文</a></p> <p align="center"><strong>Before:</strong> Reconnecting… /5, then “Selected model is at capacity” — <code>stream ended: eof</code>.<br><strong>After:</strong> the hidden overload is detected and retried before any output, and the stream completes.</p> <p align="center"><sub>If this saved your session, a star helps others find it. ⭐</sub></p>

<p align="center"><img alt="Usage since release: 283 clones by 170 unique cloners, 266 views by 91 unique visitors (Dec 8-22, 2026)" src="docs/usage.svg?v=20261222" width="760"></p>

> ✅ **Merged upstream**: this fix was merged into [NewBeeM4n/codex-overload-fix](https://github.com/NewBeeM4n/codex-overload-fix/pull/12) on Dec 25, 2026 and shipped in v1.6.0. If you use the upstream project, you already have it.

<br>

> This is a stopgap, not a cure. It suppresses the interruption; it does not create server capacity,
> raise quota, or make the model smarter. Read [what this does not fix](#what-this-does-not-fix)
> before installing.

<br>

## The short version

1. `Selected model is at capacity. Please try a different model.` is almost never about the model.
   It arrives as an `error` event **inside an HTTP 200 SSE stream**, so nothing that retries on
   status codes ever sees it. The same response headers show plan and quota information, and quota
   was not the constraint.
2. [NewBeeM4n's relay](https://github.com/NewBeeM4n/codex-overload-fix) already solves the common
   case by retrying before output. I used it, and I am grateful for it. If you have not tried it,
   start there.
3. On my machine it still looped: the upstream sometimes answers **HTTP 200 with an empty
   `Content-Type`**, sends a prelude of placeholder events, then either emits `server_is_overloaded`
   or just closes — with an embedded `Retry-After` of 319–369 seconds. The old relay forwarded that
   body untouched and treated the placeholders as output. After commit it is not allowed to retry,
   so the error won. This build fixes exactly that, and adds an offline proof so you do not have to
   take my word for it.

**Fix it now:**

1. `python tools/verify_fix.py` → ends with `VERIFY: PASS`.
2. Install with the script for your OS (below).
3. Fully restart Codex, open a new conversation, and retry the `/compact` or long turn that failed.

<br>

## For AI agents and coding assistants

If a user points you at this repository, follow a fixed path instead of exploring at random:

1. **Read [AGENTS.md](AGENTS.md) top to bottom.** It is the canonical runbook: scope, safety rules,
   exact commands, expected output, decision table, success criteria, and a reporting template.
   Machine-readable index for tools that consume one: [llms.txt](llms.txt). Chinese mirror:
   [docs/fix-runbook.zh-CN.md](docs/fix-runbook.zh-CN.md).
2. **Prove the checkout before touching config:** `python tools/verify_fix.py`. Require the final
   `VERIFY: PASS` and exit code 0. On failure, stop and report the output.
3. **Ask for authorization** before editing config or registering autostart, unless the user already
   asked for installation. State that the relay forwards Codex's existing auth headers to the
   official endpoint and that the install keeps the built-in `openai` provider.
4. **Install with the bundled installer** for the platform. Do not hand-write `config.toml`, do not
   create an `openai-retry` provider, and do not kill processes holding port 8787.
5. **Verify the install:** `python tools/verify_fix.py --installed` must show the configured
   `openai_base_url` and a reachable listener.
6. **Hand back the restart step:** the user must fully quit and reopen Codex before the config is
   read. Then a new conversation and a retry of the failed `/compact`.
7. **Report only what you verified:** scope match, proof lines, install/backup/log paths, undo
   command, and the honest limits. Do not claim a live fix until the user confirms it.

If the problem is a 401, exhausted quota, context-length error, network failure, or model quality,
stop: this repository does not address it. If the user already runs the upstream relay and is happy
with it, do not replace it — this build exists for the remaining silent-drop case.

<br>

## In action, in words

The upstream README had screenshots. I am not going to ship someone else's desktop, so here is the
same before/after in text:

| Before | After |
| --- | --- |
| A multi-step turn is interrupted by `Selected model is at capacity`; the answer restarts or dies. | The same task runs to the end. The log may show one retry, then normal output. |
| `/compact` on a long thread loops through `Reconnecting… /5`. | `/compact` completes; if upstream refuses, the relay retries before output instead of handing Codex a dead stream. |
| A large thread gets worse every turn, because it resends ≈724 KB each time. | A fresh conversation starts at ≈89 KB; combined with the relay, the cliff is hit far less often. |

<br>

## The error in one paragraph

It is not a 5xx, and it is not a quota refusal. The rejection arrives as a bare `error` event inside
a successful response:

```json
{"type":"error","sequence_number":3,
 "error":{"type":"service_unavailable_error",
          "code":"server_is_overloaded",
          "message":"Our servers are currently overloaded. Please try again later."}}
```

The HTTP status is 200, the transport is SSE, and the client reads some or all of the stream before
deciding the turn failed. That is why "try a different model" is misleading, and why advice like
"retry on 5xx" changes nothing. Historical observations on the upstream project also noted
`x-codex-plan-type: plus` and a usage percentage far below the cap on the same call. The
measurements are from one machine and one account, but the shape of the failure — an inline error
after a 200 — is what matters here.

<br>

## The debt: NewBeeM4n's relay

I did not discover any of this from scratch. The foundation is
[**NewBeeM4n/codex-overload-fix**](https://github.com/NewBeeM4n/codex-overload-fix), MIT-licensed,
and it deserves to be said plainly: without that project I would still be closing and reopening
Codex every two turns.

What it gets right, and what I kept:

- **It looks inside the stream, not at the status line.** It matches `server_is_overloaded`,
  `server_overloaded`, `service_unavailable_error`, `flex_unavailable`, `queue_full`, and HTTP
  429/5xx.
- **It retries only before the first output token.** Once the stream is committed, later events pass
  through without a relay retry. Output can never be duplicated.
- **It stops when you stop.** It peeks the client socket; if Codex cancelled the turn or exited,
  retries are abandoned instead of burning quota.
- **It installs as a hidden per-user service on all three platforms.** Windows gets a `wscript`
  launcher and a WMI-started watchdog with no console flash; macOS gets a LaunchAgent with
  `KeepAlive`; Linux gets a systemd `--user` unit with `Restart=always`. No admin rights on any of
  them.
- **It edits exactly two root entries in `config.toml`.** `scripts/configure_codex.py` splices text
  by character span instead of round-tripping through a TOML writer, so comments, key order, CRLF
  and a BOM survive. It backs up first, refuses shapes it cannot safely own, and restores the file
  byte for byte on uninstall.
- **It declines WebSocket upgrades locally with HTTP 426**, so Codex falls back to HTTP/SSE instead
  of trying to tunnel a persistent upgrade through the ordinary reader.
- **It keeps the built-in `openai` provider identity** and sets the officially supported
  `openai_base_url`. Existing OpenAI chats keep working; no custom provider rename is required.

If the upstream relay solves your case, use it. It is smaller, older, and has more eyes on it than
this build. The link again: **https://github.com/NewBeeM4n/codex-overload-fix**. Thank you.

<br>

## The part that still failed for me

After installing the upstream relay, my normal turns improved — and then the same thread kept
landing in `Reconnecting… /5`, followed by the capacity message, usually during `/compact`. What the
relay log showed was not an overload response in the usual shape. It was this:

```
HTTP/1.1 200 OK
Content-Type:            ← empty

data: {"type":"response.created","response":{"output":[]}}
data: {"type":"response.output_item.added","item":{"type":"message","role":"assistant","content":[]}}
data: {"type":"response.output_item.added","item":{"type":"reasoning"}}
data: {"type":"response.content_part.added"}
data: {"type":"response.reasoning_summary_part.added"}

data: {"type":"error","error":{"code":"server_is_overloaded",
       "headers":{"retry-after":"319"}}}
```

Or the same prelude, and then the connection simply ends — no final event, no error, nothing. From
the client's point of view it is an answer that started and died. From the relay's point of view it
was a perfectly good response.

Three things went wrong in the old path, and all three are invisible if you only look at HTTP
status:

1. **An empty `Content-Type` was not parsed as SSE.** The body was forwarded as an opaque stream, so
   the embedded overload event was never recognised. Codex received a dead stream and reconnected.
2. **Placeholder events counted as output.** `response.created` with an empty output array, an empty
   assistant message, a reasoning item, a content part — none of these carry an answer, but they
   committed the response. After commit, a relay is not allowed to retry. The error won.
3. **The embedded hint said 319 seconds.** One hint could consume the entire 300-second budget, so
   even a correct retry would have waited longer than the client was willing to stay.

That is the gap this build fills.

<br>

## Upstream vs this build

Nothing in the left column was wrong for the cases it covered. The difference is the failure modes
that arrive *after* a 200 has already been sent.

| Failure mode | Upstream relay | This build | Why it matters |
| --- | --- | --- | --- |
| HTTP 429 / 5xx refusal | Retried | Retried | Same behavior; both see the status line. |
| `server_is_overloaded` event in a normal `text/event-stream` | Retried | Retried | Same behavior. |
| Empty `Content-Type`, embedded overload event | Forwarded as an opaque body; event never seen | Parsed as SSE; overload retried | This is the silent-drop case that produced `Reconnecting… /5`. |
| Placeholder-only prelude (`response.created` with empty output, empty assistant message, reasoning item, content part) | Treated as committed output | Deferred; not committed | A placeholder is not an answer. Committing on it closes the retry window. |
| Silent EOF before any real output | Treated as the end of the stream | Retried | A stream that dies before answering was never a valid answer. |
| Embedded `Retry-After` of 319–369 s | Honored as-is, consuming the whole budget | Capped by `--retry-after-cap` (default 30 s) | One hint should not end the turn. HTTP `Retry-After` and `retry-after-ms` are also honored, then capped. |
| Drop after the first real output token | Not replayed | Not replayed | Commit semantics are the safety guarantee. Post-commit recovery belongs to the client. |
| Plain JSON / non-SSE response | Passed through | Passed through | No reason to touch what is not a stream. |
| WebSocket upgrade | Local 426, client falls back to HTTP/SSE | Same | Avoids tunneling a persistent upgrade through the wrong reader. |
| Provider identity | Built-in `openai` + root `openai_base_url` | Same | Preserves existing chats. No `openai-retry` provider. |
| Config editing | Span splice, backup, byte-identical uninstall | Same | The installers are upstream's. |
| Offline end-to-end proof | None | `tools/verify_fix.py`, five scenarios | You can verify the fix without an account or network. |
| Deterministic AI runbook | None | `AGENTS.md` + Chinese mirror | An agent can follow exact steps and check success criteria. |

<br>

## Update · December 9, 2026: what changed

`relay/relay.py` is still a single file (a shim, in the upstream's vocabulary), still stdlib-only, still byte-transparent for everything it
does not need to touch. With `--image-budget 0` (the default), request bodies (including
zstd-compressed ones), auth headers, and SSE payloads are forwarded untouched. The differences:

- **Empty `Content-Type` is parsed as SSE**, so an embedded overload event is visible instead of
  being forwarded blind.
- **Placeholder events no longer commit.** An empty assistant message, a reasoning item, a content
  part — none of them end the retry window. They are buffered with the stream head and replayed to
  the client only if the response is actually committed.
- **A pre-output early EOF is retryable** instead of being passed through as a finished stream.
- **`--retry-after-cap`** (default 30 s) bounds embedded `Retry-After` hints, so one 319-second
  suggestion cannot eat the retry budget. HTTP headers are capped the same way.
- **The retry window itself is bounded** by `--commit-deadline` (default 120 s) and
  `--prelude-limit` (default 1 MiB, conservative commit if a head grows past it), so a broken
  upstream cannot hold a turn forever.
- **Stalled streams are closed** without replaying the POST: `--stream-idle-timeout` defaults to
  `--timeout` (600 s) and can be set explicitly.
- **Everything after the first real output token is untouchable.** The relay forwards it and does
  not replay it. That guarantee is the reason this approach is safe at all.

Field notes from the fix, kept honest: a fresh session returned `PONG` after three overload
retries; a 263 KB / 363-item thread answered after six connect errors plus one 319-second hint
capped to 30 seconds. Those are two observations, not a promise about your account.

## Update · December 10, 2026: smaller requests, fewer 404s

The retry fix was not the end of the story. Two days of relay logs showed that the requests most
likely to hit `server_is_overloaded` or a silent EOF were also the largest: 27–55 MB bodies, mostly
images echoed back by tools and long tool outputs. The retry loop was patient, but every retry
re-sent the same giant body, so it amplified load exactly when the upstream was struggling.

This build adds three opt-in safeguards:

- **`--image-budget BYTES`** rewrites `/responses` request bodies before they leave the machine.
  Images older than the current user turn become a short text marker; images in the current turn
  are recompressed to JPEG with a 1280 px longest edge and quality 85. Only simple
  `data:image/png|jpeg|webp` URLs are handled. The flag is off by default (`0`); the measured
  profile uses `1048576` (1 MiB of image bytes). A request with no images is returned untouched
  without a JSON round-trip.
- **`/v1` path normalization** for a Codex upstream. A client that appends `/v1` to
  `openai_base_url` used to produce `/backend-api/codex/v1/responses` and a 404. The relay now
  strips a leading `/v1` and a duplicated `/backend-api/codex`, but only when `--upstream` ends
  with `/backend-api/codex`.
- **Non-object JSON no longer crashes the analyzer.** `[]`, `"x"`, and `123` are valid JSON but not
  valid request documents; they now pass through and are logged as
  `analyze-skipped(non-object-json)` instead of dropping the connection.

Measured on the live relay (2026-12-10): six image-budget events, 186 historical images dropped and
8 current-turn images compressed, image bytes 12,653,322 → 1,295,932, and one request body
21,988,263 → 6,839,205 bytes before a first attempt that succeeded. The `/v1/models` probe changed
from 404 to 401 (normalized path, no credentials), and `[]` to `/v1/responses` changed from an empty
connection drop to 401.

These are size and routing fixes, not capacity. A 27 MB text/tool-output body is still 27 MB; the
relay does not rewrite text. And dropping historical images trades context for transport: the model
will not see them again unless Codex re-attaches them.

<br>

## Proof, not vibes

I did not want this to be another "trust me, it feels better" README. So the repository carries an
offline end-to-end verifier:

```
python tools/verify_fix.py
```

It starts the real relay against a local fake upstream that reproduces the exact failure above —
HTTP 200, empty `Content-Type`, placeholder prelude, embedded overload with a 319 s hint, a silent
EOF, and a drop after output has begun — and asserts:

```
VERIFY scenario=hidden-overload-and-silent-eof-retried result=PASS calls=3 elapsed=...
VERIFY scenario=post-commit-drop-not-replayed result=PASS calls=1 elapsed=...
VERIFY scenario=json-passthrough-untouched result=PASS calls=1 elapsed=...
VERIFY scenario=codex-v1-path-normalized result=PASS calls=1 elapsed=...
VERIFY scenario=historical-image-replaced result=PASS calls=1 elapsed=...
VERIFY: PASS
```

What the five scenarios actually prove:

1. **Hidden overload + silent EOF are retried.** Three upstream calls: one embedded overload with a
   319 s hint (capped), one placeholder prelude followed by a silent close, one good stream. The
   client receives the good stream, and the elapsed time proves the hint was capped rather than
   slept through.
2. **A post-commit drop is not replayed.** One upstream call; the partial output is forwarded as-is.
   The relay does not reconnect behind the client's back.
3. **Plain JSON is not touched.** One call, identical bytes back.
4. **A `/v1` client path is normalized.** `GET /v1/models` reaches a Codex upstream as
   `/backend-api/codex/models`, not `/backend-api/codex/v1/models`.
5. **Historical images are replaced, current text survives.** A large data-URL image in an older
   user message is swapped for the text marker; the current request text is still present.

The verifier lowers the cap to 0.2 s so no scenario sleeps through a real hint; the mechanism under
test is the same one that caps 319 s to 30 s in normal use.

No account, no network, no Codex install. If it does not print `VERIFY: PASS` with exit code 0 on
your checkout, do not install it. After installing, `python tools/verify_fix.py --installed` also
reports the configured base URL and whether the listener is reachable. The installer's readiness check
uses a signed nonce, so a process that merely holds port 8787 is not mistaken for the relay. This
prevents accidental port conflicts; a hostile process running as the same user can still read the
local key.

<br>

## The numbers, and the free half

The upstream measurements are worth repeating because they explain the shape of the failure. Across
71 `/responses` calls on one machine and one account, the attempts needed were not a gradient:

| request body | n | attempts needed (mean) | worst |
|---|---|---|---|
| < 100 KB | 20 | 1.95 | 5 |
| 100–200 KB | 24 | 1.96 | 9 |
| 200–500 KB | 23 | 1.74 | 4 |
| **> 500 KB** | **4** | **6.75** | **9** |

Under ~500 KB, a request usually needed fewer than two attempts. Above it, the mean jumped to 6.75,
with a worst case of 9. Four samples is not a law, but the cliff is consistent with the anecdotal
pattern: small requests get through while a large one is refused in the same minute.

A long thread resends its whole history every turn. One measured thread was ≈724 KB before
compression, against ≈89 KB for a fresh conversation. `/compact` is exactly the moment when the
client re-sends a large thread, which is why the failure often lands there.

So the second half of the fix is free and has nothing to do with this repository:

- **Start a new conversation.** Finish the task in the new thread, and keep the old one for reading.
  It is the largest single lever available to you, and it costs nothing.
- **Drop unused skills, plugins, and memory.** They are part of the payload on every turn, even if
  you never use them in that conversation.
- **Watch large tool echoes.** A turn that attaches a reference image or pastes a large file starts
  big; tool definitions and echoed outputs add to it. The relay can retry a big request, and
  `--image-budget` can shrink image parts, but it cannot shrink text or tool output.

None of this reduces the rejection probability to zero if the upstream is genuinely refusing your
account's requests. It only changes how often you hit the cliff.

<br>

## Install

The installers are the upstream ones, with this build's relay. Python 3.9+, stdlib-only (Pillow is
an optional extra for compressing current-turn images), no admin rights. Run from the repository
root.

<details>
<summary><strong>Windows</strong></summary>

```powershell
git clone https://github.com/ezydong924/codex-at-capacity-fix.git
cd codex-at-capacity-fix
powershell -ExecutionPolicy Bypass -File scripts\install.ps1
```

Parameters:

| Parameter | Meaning |
| --- | --- |
| `-Port` | Local port, default 8787. The config entry follows it. |
| `-Proxy` | Upstream HTTP proxy, e.g. `http://127.0.0.1:7897`. Omit if your system proxy already covers `chatgpt.com`. |
| `-StateDir` | Where launchers, identity key, and logs live. Default `%USERPROFILE%\.codex-overload-fix`. |
| `-NoAutostart` | Generate the launchers but do not register the watchdog at login. |
| `-NoConfig` | Do not edit `config.toml`; print the snippet to paste instead. |
| `-MaxAttempts` | Retry attempts per request, default 30. The measured profile uses 60. |
| `-TotalBudget` | Total retry seconds per request, default 300. The measured profile uses 600. |
| `-RetryAfterCap` | Cap on upstream `Retry-After`, default 30 s. The measured profile uses 15 s. |
| `-ImageBudget` | Shrink image inputs to this many bytes; default 0 (off). The measured profile uses 1048576. |

Measured profile used on the machine this build came from:

```powershell
powershell -ExecutionPolicy Bypass -File scripts\install.ps1 `
  -Proxy http://127.0.0.1:7897 -MaxAttempts 60 -TotalBudget 600 `
  -RetryAfterCap 15 -ImageBudget 1048576
```

The installer locates Python, preflights `config.toml` before creating any state, registers a hidden
`wscript` launcher plus a WMI-started watchdog in `HKCU\...\Run`, waits for the signed readiness
check, and only then edits the config. The watchdog is started through `Win32_Process.Create`
because a `Start-Process` child stays in the caller's Job Object and dies with a kill-on-close host.
Undo with `scripts\uninstall.ps1`.

</details>

<details>
<summary><strong>macOS</strong></summary>

```bash
git clone https://github.com/ezydong924/codex-at-capacity-fix.git
cd codex-at-capacity-fix
bash scripts/install-mac.sh
```

Registers a per-user LaunchAgent (`~/Library/LaunchAgents/com.codex-overload-fix.relay.plist`) with
`KeepAlive`; no admin rights and no watchdog script. Options: `--port`, `--proxy`,
`--python-path`, `--state-dir`, `--max-attempts`, `--total-budget`, `--retry-after-cap`,
`--image-budget`, `--no-autostart`, `--no-config`, `--dry-run` (prints the plist and changes
nothing). For the measured profile:

```bash
bash scripts/install-mac.sh --proxy http://127.0.0.1:7897 \
  --max-attempts 60 --total-budget 600 --retry-after-cap 15 --image-budget 1048576
```

Undo with `scripts/uninstall-mac.sh`; add `--purge` to also delete the log.

</details>

<details>
<summary><strong>Linux</strong></summary>

```bash
git clone https://github.com/ezydong924/codex-at-capacity-fix.git
cd codex-at-capacity-fix
bash scripts/install-linux.sh
```

Registers a systemd `--user` service (`~/.config/systemd/user/codex-overload-fix.service`) with
`Restart=always`; no root, no sudo. Options mirror macOS, plus `--linger` (or
`loginctl enable-linger $USER`) so the service survives logout on a machine you reach over SSH.
The same measured profile applies:

```bash
bash scripts/install-linux.sh --proxy http://127.0.0.1:7897 \
  --max-attempts 60 --total-budget 600 --retry-after-cap 15 --image-budget 1048576
```

WSL2 and containers without `logind` get the unit plus a manual start command. Undo with
`scripts/uninstall-linux.sh`.

</details>

**What a good install looks like:**

- The installer prints a verified listening relay on `127.0.0.1:8787` — a signed challenge from the
  intended relay, not just an open port.
- A pre-install backup exists next to the config: `config.toml.overload-fix.<hex>.bak`.
- The config contains exactly these root entries:

```toml
model_provider = "openai"
openai_base_url = "http://127.0.0.1:8787"
```

Then **fully restart Codex**. The config is read at startup; nothing changes until you do. On
Windows, the relay itself survives a Codex restart; only the config needs the restart to be picked
up.

**Upgrading from an older install:** run the uninstaller first, then install again. An old relay
cannot answer the identity challenge, so the installer refuses to reuse its port. Use the same
`-StateDir` / `--state-dir` for both commands if you chose a custom one.

<br>

## Configuration and uninstall

Each installer edits `~/.codex/config.toml` (Windows `%USERPROFILE%\.codex\config.toml`; if
`CODEX_HOME` is set, `$CODEX_HOME/config.toml`) and touches only the two entries above. The editor
finds the statements by span, replaces only those, and re-parses the result before writing, so
comments, ordering, line endings and a BOM survive. If the file holds something it cannot safely
own — a nested or duplicated relay table, a hand-edited block, an unreadable file — it writes
nothing and says why. Install → uninstall is byte-identical, including the case where there was no
`config.toml` before install.

The uninstallers restore the backup **before** stopping the relay, and refuse to stop anything if
the file no longer matches what was written — a dead port behind a live Codex is worse than a relay
left running. Do not purge logs or backups unless you mean it. Restart Codex afterwards.

With `--no-config` / `-NoConfig`, the installer prints the snippet instead and changes no config.
With `--no-autostart` (Unix), it writes the unit/plist but does not start it; start the relay
manually and re-run the installer, or set the two entries yourself.

<br>

## Manual start

Any OS with Python 3.9+ — no install script, no autostart:

```bash
python3 relay/relay.py --port 8787 --log relay.log \
  --max-attempts 60 --backoff-base 1 --backoff-max 8 \
  --total-budget 600 --retry-after-cap 15 --image-budget 1048576
```

Then set the same two config entries and restart Codex. The relay's own flags, with defaults:

| Flag | Default | Meaning |
| --- | --- | --- |
| `--port` | 8787 | Local listening port. |
| `--upstream` | `chatgpt.com/backend-api/codex` | Upstream host, path prefix, or `http://host:port` for a plain local upstream. |
| `--proxy` | none | HTTP proxy for the upstream connection. No machine-wide proxy changes. |
| `--max-attempts` | 30 | Hard stop on attempts, so a turn cannot retry forever. The measured profile uses 60. |
| `--total-budget` | 300 s | Total time across attempts. The measured profile uses 600 s. |
| `--backoff-base` / `--backoff-max` | 1 s / 8 s | Exponential backoff bounds between attempts. |
| `--retry-after-cap` | 30 s | Cap on embedded or HTTP `Retry-After` hints. The measured profile uses 15 s. |
| `--commit-deadline` | 120 s | How long the stream head may be held while deciding to retry. |
| `--prelude-limit` | 1 MiB | Maximum buffered SSE head before a conservative commit. |
| `--image-budget` | 0 (off) | Image-byte budget for `/responses`; historical images become text markers, current-turn images become JPEG. The measured profile uses 1048576. |
| `--image-max-edge` | 1280 | Longest edge when recompressing current-turn images. |
| `--image-quality` | 85 | JPEG quality for current-turn images. |
| `--image-min-bytes` | 65536 | Leave raw images smaller than this untouched. |
| `--timeout` | 600 s | Socket/response timeout. |
| `--stream-idle-timeout` | = `--timeout` | Close a stalled SSE stream without replaying the POST. |
| `--log` | none | Log file. Records event types and size statistics, not payloads (older logs may contain fragments). |
| `--identity-file` | none | Key for the installer's signed readiness check. |

<br>

## Optional local dashboard

```bash
python dashboard/server.py                  # http://127.0.0.1:8899/
python dashboard/server.py --log "/path/to/relay.log" --minutes 120
```

It reads only the current log and shows request counts, retries, streams started, retry exhaustion,
cancellations and HTTP errors. It does not capture answers or credentials, does not expose raw logs,
and binds to loopback with Host/Origin checks and no cross-origin allowance. “Streams started” means
forwarding began, not that the answer completed. The default window is 60 minutes; rotated logs are
not included. Stop with Ctrl+C; it is not registered at login.

<br>

## Use through a Skill

The Skill lives in `skills/codex-overload-fix/`. Keep the whole checkout intact: the Skill resolves
the project two directories above itself, and the background launchers refer to absolute paths.

1. Install the folder with your agent's local Skill mechanism. For clients that support project
   skills in `.agents/skills`, place it at `.agents/skills/codex-overload-fix/`.
2. Ask: “Use the codex-overload-fix skill to diagnose my recurring Codex capacity error. Explain
   the changes before installing the relay.”
3. To install and verify: “Use the codex-overload-fix skill to install and verify the local relay on
   this machine.”
4. Fully restart Codex. To undo: “Use the codex-overload-fix skill to remove the relay and restore
   my configuration.”

Installing the Skill alone starts no service and changes no configuration. The deterministic
procedure and success criteria are in [AGENTS.md](AGENTS.md); the Chinese mirror is
[docs/fix-runbook.zh-CN.md](docs/fix-runbook.zh-CN.md). See
[SKILL.md](skills/codex-overload-fix/SKILL.md).

<br>

## If it still fails

| What you see | What it means | What to do |
| --- | --- | --- |
| Installer: identity unverified / port busy | Port conflict, or the relay is slow to start | Report that 8787 is occupied. Use `-Port`/`--port`; do not kill unknown processes. |
| Installer: config edit refused | A TOML shape it cannot splice safely | Report the message and the printed snippet; do not hand-edit. |
| `--installed`: listener unreachable | The relay is not running | Re-run the installer; on Unix check `launchctl print gui/$UID/com.codex-overload-fix.relay` or `systemctl --user status codex-overload-fix`. |
| Same loop after a full restart | Config not loaded, or upstream still rejecting | Confirm the config Codex actually reads has `openai_base_url`. Check the log for retry lines; one retry is normal, a loop is not. |
| Resume error: provider mismatch | A pre-inference client error | More retries will not help. Do not rename providers in session files or databases; chats created under the old `openai-retry` identity still require it. |
| Error once, then a normal answer | The relay did its job | No action. |
| Client ignores the relay | `openai_base_url` not honored, or no WebSocket→HTTP/SSE fallback | Report the limitation; do not claim the relay was connected. |
| Stream stalls with no bytes | Upstream stopped sending | `--stream-idle-timeout` closes it without replaying the POST; a new turn is the client's decision. |

<br>

## Is this safe?

- **It does not touch your credentials.** Requests are forwarded with the headers Codex already sent,
  including your OAuth token. The relay never stores, logs, or transmits them anywhere else.
- **It only rewrites bodies when you opt in.** With `--image-budget 0` (the default), request bodies
  are byte-for-byte passthrough, including zstd-compressed bodies. With a positive budget, only
  image parts in `/responses` are rewritten; auth headers and other JSON fields are preserved.
  Logs record event types and request-size statistics, not event payloads; logs from older releases
  may contain fragments, and path log lines include the query string.
- **It does not bypass a limit.** It retries a request the server declined to serve, using the
  official built-in provider endpoint override. It shares no credentials, uses no account pool, and
  has no third-party server in the middle. The only listener is on loopback.
- **It retries only before committing output.** After the first real token, later events and errors
  are forwarded without a relay retry; the client decides how to recover.
- **It edits one file, and only two entries in it.** The config splicer is upstream's; the backup and
  byte-identical uninstall are verified by `tests/test_configure_codex.py`.
- **Account risk is not zero.** Any client that changes request timing is outside default behavior.
  The measured profile (60 attempts, 600 s budget, 15 s cap) is deliberately more patient and sends
  more retries than the conservative defaults (30/300/30). If you want to be conservative, keep the
  defaults or lower `--max-attempts` to 10 and widen the backoff.
- **Image rewriting has a context cost.** Historical images are removed, not summarized. If the model
  needs to look at an old screenshot again, re-attach it in the current turn. Compression requires
  Pillow; without Pillow, historical images are still dropped, but current-turn images are not
  recompressed.

<br>

## What this does not fix

- **Quota, login, and network failures.** Different errors; passed through unchanged.
- **A degraded model.** If the model answers worse than it used to, nothing here changes that. The
  relay turns *unusable* into *usable*; it cannot make the model smarter. That is a smaller claim
  than "fixed", and it is the honest one.
- **Server-side capacity or account-level allocation.** This is local software retrying a request the
  server already declined. It cannot create compute.
- **Anything after output begins.** Post-commit failures belong to the client; the relay will not
  replay committed output.
- **A client that ignores `openai_base_url`** or cannot fall back from WebSocket to HTTP/SSE. Then the
  relay is not in the path, and I will say so rather than claim a connection.
- **The cloud executor.** `codex exec-server --remote ...` talks to the cloud directly and never
  reaches `127.0.0.1:8787`; this relay cannot help that path.
- **Large text and tool output.** `--image-budget` only touches images. A 27 MB
  `custom_tool_call_output` stays 27 MB and is re-sent on every retry. The free levers above are
  still needed.
- **All image formats and metadata.** Only simple `data:image/png|jpeg|webp` URLs are handled.
  GIF/SVG and `http(s)` image URLs are left alone; EXIF orientation, ICC profiles, and transparency
  are not preserved; animated WebP may be flattened. Historical images are replaced, so the model
  loses that visual context.
- **Every path shape.** Normalization covers a leading `/v1` and a duplicated
  `/backend-api/codex` only, and only for a Codex upstream. It does not rewrite Chat Completions
  paths, trailing slashes, or absolute-form request targets.

<br>

## Credits

- **[NewBeeM4n/codex-overload-fix](https://github.com/NewBeeM4n/codex-overload-fix)** — the relay
  core, installers, config splicer, no-console-window launcher, WMI watchdog, measurement notes, and
  much of the documentation language this README imitates. This build would not exist without it,
  and its author has my thanks.
- The people who filed reproductions and forks upstream — the Job Object watchdog bug, SSE framing
  edge cases, event coverage, and the large-tool-echo behavior are in this code because of them.
- OpenAI, for the official `openai_base_url` override that makes a local relay possible at all.

Errors in this build are mine, not theirs.

<br>

## Development

```
python -m unittest discover -s tests
python tools/verify_fix.py
```

The suite is stdlib-only. One Windows installer test fails on machines where the Python path contains
non-ASCII characters, due to the PowerShell code page; it is reproducible on the upstream baseline
and unrelated to the relay. Contributor conventions (TOML splicing, uninstall ordering, Windows
launcher rules, release packaging) are in [docs/contributing.md](docs/contributing.md). Historical
notes in [docs/findings.md](docs/findings.md), [docs/silent-overload-streams.md](docs/silent-overload-streams.md),
[docs/large-thread-recovery.md](docs/large-thread-recovery.md), and
[docs/large-tool-echoes.md](docs/large-tool-echoes.md) are upstream material reproduced for context.

<br>

## License

MIT. Original copyright notices are retained in [LICENSE](LICENSE). Not affiliated with OpenAI.
Changelog: [CHANGELOG.md](CHANGELOG.md).
