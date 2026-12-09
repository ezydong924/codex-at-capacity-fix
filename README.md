<br>

<h1 align="center">Codex “Selected model is at capacity”</h1>

<p align="center"><strong>The error is not what it says. Someone else already fixed most of it. This is the part that still broke for me.</strong></p>

<p align="center"><sub>Local only &nbsp; / &nbsp; Python 3.9+ &nbsp; / &nbsp; stdlib only &nbsp; / &nbsp; Windows · macOS · Linux &nbsp; / &nbsp; MIT</sub></p>

<p align="center"><a href="#the-short-version">Short version</a> · <a href="#the-debt-newbeem4ns-relay">The debt</a> · <a href="#the-part-that-still-failed-for-me">What still failed</a> · <a href="#install">Install</a> · <a href="AGENTS.md">AI runbook</a> · <a href="docs/fix-runbook.zh-CN.md">中文手册</a></p>

<p align="center"><a href="README.zh-CN.md">简体中文</a></p>

<br>

> This is a stopgap, not a cure. It suppresses the interruption; it does not create server capacity,
> raise quota, or make the model smarter. Read [what this does not fix](#what-this-does-not-fix)
> before installing.

<br>

## The short version

1. `Selected model is at capacity. Please try a different model.` is almost never about the model.
   It arrives as an `error` event **inside an HTTP 200 SSE stream**, so nothing that retries on
   status codes ever sees it.
2. [NewBeeM4n's relay](https://github.com/NewBeeM4n/codex-overload-fix) already solves the common
   case by retrying before output. I used it, and I am grateful for it. Start there if you have not.
3. On my machine it still looped: the upstream sometimes answers **HTTP 200 with an empty
   `Content-Type`**, sends a prelude of placeholder events, then either emits `server_is_overloaded`
   or just closes — with a `Retry-After` of 319–369 seconds. The old relay forwarded that body
   untouched and treated the placeholders as output. This build fixes exactly that, and adds an
   offline proof so you do not have to take my word for it.

**Fix it now:** `python tools/verify_fix.py` → `VERIFY: PASS`; install with the script for your OS;
fully restart Codex; open a new conversation and retry the `/compact` that failed.

<br>

## The debt: NewBeeM4n's relay

I did not discover any of this from scratch. The foundation is
[**NewBeeM4n/codex-overload-fix**](https://github.com/NewBeeM4n/codex-overload-fix), MIT-licensed,
and it deserves to be said plainly: without that project I would still be closing and reopening
Codex every two turns.

What it gets right, and what I kept:

- It recognises the overload **inside the stream**, not at the status line — `server_is_overloaded`,
  `service_unavailable_error`, `flex_unavailable`, `queue_full`, HTTP 429/5xx.
- It retries **only before the first output token**, so the same answer can never appear twice.
- It installs as a hidden per-user service on all three platforms, and edits exactly two root
  entries in `config.toml` — splicing text instead of re-serialising TOML, with a backup and a
  byte-identical uninstall.
- The Windows launcher deliberately avoids a console window, because a flashing window every few
  seconds is its own bug. That work is not mine.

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

Or the same prelude, and then the connection simply ends — no final event, no error, nothing.

Two things went wrong in the old path, and both are invisible if you only look at HTTP status:

1. **An empty `Content-Type` was not parsed as SSE.** The body was forwarded as an opaque stream, so
   the embedded overload event was never recognised. Codex received a dead stream and reconnected.
2. **Placeholder events counted as output.** `response.created` with an empty output array, an empty
   assistant message, a reasoning item, a content part — none of these carry an answer, but they
   committed the response. After commit, a relay is not allowed to retry. The error won.

There was a third, quieter failure: the embedded hint said 319 seconds. One hint could consume the
entire 300-second budget, so even a correct retry would have waited longer than the client was
willing to stay.

That is the gap this build fills.

<br>

## What changed

`relay/relay.py` is still a single file, still stdlib-only, still byte-transparent for everything it
does not need to touch. The differences:

- **Empty `Content-Type` is parsed as SSE**, so an embedded overload event is visible instead of
  being forwarded blind.
- **Placeholder events no longer commit.** An empty assistant message, a reasoning item, a content
  part — none of them end the retry window.
- **A pre-output early EOF is retryable** instead of being passed through as a finished stream.
- **`--retry-after-cap`** (default 30 s) bounds embedded `Retry-After` hints, so one 319-second
  suggestion cannot eat the retry budget.
- Everything after the first real output token is still untouchable: the relay forwards it and does
  not replay. That guarantee is the reason this approach is safe at all.

Field notes from the fix, kept honest: a fresh session returned `PONG` after three overload
retries; a 263 KB / 363-item thread answered after six connect errors plus one 319-second hint
capped to 30 seconds. Those are two observations, not a promise about your account.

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
VERIFY: PASS
```

No account, no network, no Codex install. If it does not print `VERIFY: PASS` with exit code 0 on
your checkout, do not install it. After installing, `python tools/verify_fix.py --installed` also
reports the configured base URL and whether the listener is reachable.

<br>

## Why big threads make it worse — and the free half

The upstream measurements are worth repeating because they explain the shape of the failure. Across
71 `/responses` calls on one machine and one account, the attempts needed were not a gradient:

| request body | n | attempts needed (mean) | worst |
|---|---|---|---|
| < 100 KB | 20 | 1.95 | 5 |
| 100–200 KB | 24 | 1.96 | 9 |
| 200–500 KB | 23 | 1.74 | 4 |
| **> 500 KB** | **4** | **6.75** | **9** |

A long thread resends its whole history every turn. One measured thread was ≈724 KB before
compression, against ≈89 KB for a fresh conversation. So the second half of the fix is free and has
nothing to do with this repository:

**Start a new conversation.** Finish the task in the new thread, and keep the old one for reading.
It is the largest single lever available to you, and it costs nothing.

<br>

## Install

The installers are the upstream ones, with this build's relay. Python 3.9+, no dependencies, no
admin rights.

<details>
<summary><strong>Windows</strong></summary>

```powershell
git clone https://github.com/ezydong924/codex-at-capacity-fix.git
cd codex-at-capacity-fix
powershell -ExecutionPolicy Bypass -File scripts\install.ps1
```

`-Proxy http://127.0.0.1:7897` if you have your own HTTP proxy; `-Port`, `-StateDir`, `-NoConfig`,
`-NoAutostart` behave as documented. Launchers, identity key and log live in
`%USERPROFILE%\.codex-overload-fix`. Undo with `scripts\uninstall.ps1`.

</details>

<details>
<summary><strong>macOS</strong></summary>

```bash
git clone https://github.com/ezydong924/codex-at-capacity-fix.git
cd codex-at-capacity-fix
bash scripts/install-mac.sh
```

A per-user LaunchAgent, `KeepAlive` restarts it. `--dry-run` prints the plist without changing
anything. Undo with `scripts/uninstall-mac.sh` (`--purge` also deletes the log).

</details>

<details>
<summary><strong>Linux</strong></summary>

```bash
git clone https://github.com/ezydong924/codex-at-capacity-fix.git
cd codex-at-capacity-fix
bash scripts/install-linux.sh
```

A systemd `--user` service, `Restart=always`. On a machine you reach over SSH, add `--linger` (or
`loginctl enable-linger $USER`). Undo with `scripts/uninstall-linux.sh`.

</details>

**What a good install looks like:** a verified relay on `127.0.0.1:8787`; a backup
`config.toml.overload-fix.<hex>.bak`; and these two root entries in your config:

```toml
model_provider = "openai"
openai_base_url = "http://127.0.0.1:8787"
```

Then **fully restart Codex**. The config is read at startup; nothing changes until you do.

If the installer refuses to edit `config.toml`, it writes nothing and prints the snippet. That is
deliberate. Do not hand-edit around it — report the message instead.

<br>

## Verify, restore, and the rest

- **Live check:** restart Codex, start a new conversation, send a trivial prompt, and retry the
  `/compact` that failed. A single retry line in the log is normal; a loop is not.
- **Uninstall:** run the matching uninstaller. Config is restored from the backup *before* the relay
  is stopped. Do not purge logs or backups unless you mean it.
- **Manual start** (any OS): `python3 relay/relay.py --port 8787 --log relay.log --max-attempts 30
  --backoff-base 1 --backoff-max 8`, then set the two config entries.
- **Dashboard** (optional): `python dashboard/server.py`, open
  `http://127.0.0.1:8899/`. Log-derived counts only; it never captures answers or credentials.
- **Skill**: the deterministic procedure lives in [AGENTS.md](AGENTS.md); a Chinese mirror is in
  [docs/fix-runbook.zh-CN.md](docs/fix-runbook.zh-CN.md); the installable Skill is in
  `skills/codex-overload-fix/`. It starts no service by itself.

<br>

## If it still fails

| What you see | What it means | What to do |
| --- | --- | --- |
| Installer: identity unverified / port busy | Port conflict or slow start | Report that 8787 is occupied. Use `-Port`/`--port`; do not kill processes. |
| Installer: config edit refused | A TOML shape it cannot splice safely | Report the message; do not hand-edit. |
| `--installed`: listener unreachable | The relay is not running | Re-run the installer; on Unix check `launchctl print` / `systemctl --user status`. |
| Same loop after a full restart | Config not loaded, or upstream still rejecting | Confirm the config Codex reads has `openai_base_url`; check the log for retry lines. |
| Resume error: provider mismatch | A pre-inference client error | More retries will not help. Do not rename providers in session files or databases. |
| One error, then a normal answer | The relay did its job | No action. |

<br>

## What this does not fix

- **Quota, login, and network failures.** Different errors; passed through unchanged.
- **A degraded model.** If the model answers worse than it used to, nothing here changes that. The
  relay turns *unusable* into *usable*; it cannot make the model smarter.
- **Server-side capacity or account-level allocation.** This is local software retrying a request
  the server already declined. It shares no credentials, bypasses no quota, and impersonates no one.
- **Anything after output begins.** Post-commit failures belong to the client; the relay will not
  replay committed output.
- **A client that ignores `openai_base_url`** or cannot fall back from WebSocket to HTTP/SSE. Then
  the relay is not in the path, and I will say so rather than claim a connection.
- **Zero account risk.** Any client that changes request timing is outside default behaviour. If you
  want to be conservative, lower `--max-attempts` to 10 and widen the backoff.

<br>

## Credits

- **[NewBeeM4n/codex-overload-fix](https://github.com/NewBeeM4n/codex-overload-fix)** — the relay,
  installers, config splicer, no-console-window work, and the measurements quoted above. This build
  would not exist without it, and its author has my thanks.
- The people who filed reproductions and forks upstream — the Job Object watchdog bug, SSE framing
  edge cases, and event coverage are in this code because of them.
- OpenAI, for the official `openai_base_url` override that makes a local relay possible at all.

Errors in this build are mine, not theirs.

<br>

## License

MIT. Original copyright notices are retained in [LICENSE](LICENSE). Not affiliated with OpenAI.
Historical notes in `docs/` are upstream material reproduced for technical context; the verifier,
the silent-drop fix, and the runbooks are maintained here. Changelog:
[CHANGELOG.md](CHANGELOG.md).