# AGENTS.md — deterministic fix runbook

You are an AI agent. Your job: make recurring Codex capacity interruptions stop for your user, or
prove the problem is out of scope. Follow the steps in order. Do not improvise file edits.

## 0. Read order and repository map

Read this file top to bottom first. For the user-facing explanation and the explicit comparison with
the upstream relay, read `README.md` sections **The error in one paragraph**, **Upstream vs this
build**, and **What this does not fix**. A machine-readable index is in `llms.txt`. Chinese users:
`docs/fix-runbook.zh-CN.md` mirrors this runbook.

| Path | What it is | May you run it? |
| --- | --- | --- |
| `relay/relay.py` | The shim. Single file, stdlib only. | Run it; edit only for development tasks. |
| `scripts/install*.ps1`, `install-*.sh` | Platform installers. | Run as this runbook says. |
| `scripts/uninstall*.ps1`, `uninstall-*.sh` | Reversible removal. | Run as this runbook says. |
| `scripts/configure_codex.py` | Config splicer used by the installers. | Do not edit or call with invented arguments. |
| `tools/verify_fix.py` | Offline end-to-end proof. | Run it; treat it as a black box. |
| `tests/` | Stdlib test suite. | Run it for development. |
| `dashboard/server.py` | Optional log dashboard. | Run only on request. |
| `skills/codex-overload-fix/SKILL.md` | Agent Skill entry. | Read; install only if asked. |
| `docs/fix-runbook.zh-CN.md` | Chinese mirror of this runbook. | Read. |
| `docs/contributing.md` | Development conventions. | Read only for development. |
| `LICENSE` | MIT with the original copyright. | Never edit. |

Runtime state is outside the repository: Windows `%USERPROFILE%\.codex-overload-fix` (launchers,
identity key, `relay.log`), Unix the installer's state directory. Config is `$CODEX_HOME/config.toml`
or `~/.codex/config.toml`.

## 1. Scope check (do this first)

This repository applies **only** when the user reports all of:

- `Selected model is at capacity. Please try a different model.` on normal turns, and/or
- Codex repeatedly showing `Reconnecting… 5` and retrying mid-answer, and/or
- `/compact` failing with the same capacity message.

It does **not** apply to: expired login (401), exhausted usage quota (a limit/quota message, not
"capacity"), context-length errors, network failure, model quality complaints, or other providers.
If the report does not match, stop and say why.

If the user already runs the upstream relay and is satisfied, do not replace it for its own sake.
This build exists for the remaining silent-drop case (HTTP 200, empty `Content-Type`, placeholder
prelude, early EOF, oversized `Retry-After`), not as a competitor.

Cause in one sentence: the capacity rejection arrives as an `error` event
(`code: "server_is_overloaded"`) inside an HTTP **200** SSE stream, often after a placeholder-only
prelude, so retry logic that only looks at HTTP status codes never fires. "Try a different model" is
not a diagnosis.

## 2. Hard safety rules (never violate)

- Never read, print, or copy `auth.json`, tokens, full request bodies, or session databases.
- Never hand-write or library-rewrite `config.toml`. Use the bundled installers /
  `scripts/configure_codex.py`; it refuses shapes it cannot safely splice and backs up first.
- Keep the built-in `openai` provider. Do **not** create an `openai-retry` provider.
- If the port is occupied or a preflight refuses, stop and report the reason. Do not kill unknown
  processes and do not edit TOML by hand.
- The relay forwards the client's existing auth headers to the official endpoint. Installing it
  changes local config only; it never changes accounts, quota, or provider identity.
- Retries happen only before the first output token; output is never duplicated.
- Python 3.9+, standard library only. No pip installs. Pillow is optional and only enables
  compression of current-turn images; historical images are replaced even without it.
- `--image-budget 0` is byte-for-byte passthrough. A positive budget rewrites image parts only; do
  not claim bodies are untouched when it is enabled. Historical images are discarded, not summarized.
- Path normalization is limited to a leading `/v1` and a duplicated `/backend-api/codex` on a Codex
  upstream. Do not promise Chat Completions, trailing-slash, or absolute-form rewriting.
- The cloud executor (`codex exec-server --remote ...`) bypasses the local relay; do not claim it is
  covered.

## 3. Step 0 — prove the fix on this checkout (offline, no account needed)

Run from the repository root:

```
python tools/verify_fix.py
```

Expected output ends with:

```
VERIFY scenario=hidden-overload-and-silent-eof-retried result=PASS calls=3 elapsed=...
VERIFY scenario=post-commit-drop-not-replayed result=PASS calls=1 elapsed=...
VERIFY scenario=json-passthrough-untouched result=PASS calls=1 elapsed=...
VERIFY scenario=codex-v1-path-normalized result=PASS calls=1 elapsed=...
VERIFY scenario=historical-image-replaced result=PASS calls=1 elapsed=...
VERIFY: PASS
```

Exit code 0. The verifier launches the real relay against a fake plain-HTTP upstream that reproduces
the exact failure: empty `Content-Type`, placeholder-only prelude, an embedded overload event with a
319-second hint, a silent EOF, and a post-output drop. It also checks that `GET /v1/models` reaches a
Codex upstream as `/backend-api/codex/models`, and that `--image-budget` replaces a historical image
without losing the current text. If any scenario FAILs, stop and report the output; do not install.

## 4. Step 1 — install

Confirm with the user before changing configuration or registering autostart (unless they already
asked for installation). Run from the repository root.

**Windows**

```
powershell -NoProfile -ExecutionPolicy Bypass -File scripts/install.ps1
powershell -NoProfile -ExecutionPolicy Bypass -File scripts/install.ps1 -Proxy http://127.0.0.1:7897
```

**macOS**

```
bash scripts/install-mac.sh
bash scripts/install-mac.sh --proxy http://127.0.0.1:7897
```

**Linux**

```
bash scripts/install-linux.sh
bash scripts/install-linux.sh --proxy http://127.0.0.1:7897
```

Pass the user's own HTTP proxy only when they name one; never guess one. Other options:
`--port`, `--state-dir`, `--max-attempts`, `--total-budget`, `--retry-after-cap`,
`--image-budget`, `--no-autostart`, `--no-config`, `--dry-run` (`-NoConfig`, `-StateDir`,
`-Port`, `-MaxAttempts`, `-TotalBudget`, `-RetryAfterCap`, `-ImageBudget` on Windows).
`--dry-run` changes nothing.

The measured profile (60 attempts, 600 s budget, 15 s cap, 1 MiB image budget) is opt-in. Use it only
when the user asks for the same profile as the original machine, after stating the tradeoff: more
retries mean more load when upstream is struggling, and historical images lose visual context.
Never add a proxy the user did not name.

```
bash scripts/install-linux.sh --max-attempts 60 --total-budget 600 \
  --retry-after-cap 15 --image-budget 1048576
```

Expected success signals:

- `✓ verified relay listening on 127.0.0.1:8787` (Windows wording; Unix prints an equivalent
  readiness line only after the service manager reports running).
- `config.toml` now has exactly these root entries:
  `model_provider = "openai"` and `openai_base_url = "http://127.0.0.1:8787"`.
- A pre-install backup `config.toml.overload-fix.<hex>.bak` exists next to the config.
- Windows log: `%USERPROFILE%\.codex-overload-fix\relay.log`. macOS/Linux logs live in the state
  directory chosen by the installer.

If the installer prints the snippet instead of editing (`--no-config`, refused preflight, or no
autostart support), **report the remaining manual step**; do not hand-edit for the user.

## 5. Step 2 — verify the installation

```
python tools/verify_fix.py --installed
```

Expected extra lines:

```
VERIFY installed=config openai_base_url=http://127.0.0.1:8787
VERIFY installed=listener reachable 127.0.0.1:8787
VERIFY: PASS
```

`--installed` is informational: it reads `CODEX_HOME` (default `~/.codex`) and opens a TCP connection
to the configured port. Do not probe the relay's health endpoint ad hoc; it requires a signed nonce
and is not a supported standalone check.

## 6. Step 3 — restart and live smoke test

1. Ask the user to **fully quit and reopen Codex** (config is read at startup). On Windows also log
   out/in if the installer said so; the background relay itself survives restarts.
2. Start a **new conversation** (a long thread resends hundreds of KB per turn; a fresh one is small).
3. Send a trivial prompt. Expected: a normal answer with no capacity message.
4. Re-run the failing `/compact` on the affected thread. Expected: it completes without the loop.
5. If the error still appears, the relay retried but upstream kept rejecting, or the client ignored
   the config. Check the log for retry lines, then follow the table below.

Report honestly: offline verification PASS and listener reachability are facts; a live fix is only
claimed if the user confirms it after restart.

## 7. Troubleshooting decision table

| Symptom | Meaning | Action |
| --- | --- | --- |
| Installer: `relay identity could not be verified` / port busy | Port conflict or slow start | Stop; report port 8787 is occupied. Do not kill the process. Suggest `-Port`/`--port` and rerun. |
| Installer: config edit refused | TOML shape it cannot safely splice | Report the message and the printed snippet; do not hand-edit. |
| `verify_fix.py --installed`: listener unreachable | Relay not running | Re-run installer; on Unix check `launchctl print gui/$UID/com.codex-overload-fix.relay` or `systemctl --user status codex-overload-fix`. |
| Error persists after restart | Config not loaded or upstream still rejecting | Confirm `openai_base_url` in the config Codex actually reads (`CODEX_HOME`). Check log for `retry` lines. |
| Resume error mentioning provider mismatch | Before-inference client error | Not fixed by more retries. Do not edit session files or databases to rename providers. |
| Error once, then answer succeeds | Normal retry | Expected behavior; no action. |
| Login/401/quota/context-length error | Out of scope | Say so; this relay does not address it. |

## 8. Uninstall

```
powershell -NoProfile -ExecutionPolicy Bypass -File scripts/uninstall.ps1
bash scripts/uninstall-mac.sh     # add --purge to also delete logs
bash scripts/uninstall-linux.sh
```

Config is restored from the backup **before** the relay is stopped. Do not purge logs or backups
unless the user asks.

## 9. Success criteria (all must hold before you report "fixed")

1. `python tools/verify_fix.py` → `VERIFY: PASS`.
2. `python tools/verify_fix.py --installed` → configured base URL + reachable listener.
3. User has fully restarted Codex and confirms a normal turn answered without the capacity message.
4. The previously failing `/compact` (or long turn) completed.

## 10. Reporting back (template)

Use this shape, and fill in only what you actually verified:

- **Scope:** matched, or not matched (with the reason).
- **Proof:** paste the five scenario lines and `VERIFY: PASS`.
- **Installed:** yes/no; port; config path; backup path; log path; whether `--image-budget` is on.
- **Needs the user:** fully restart Codex, then open a new conversation and retry `/compact`.
- **Undo:** the exact uninstall command for this OS.
- **Limits:** stopgap; no quota, login, network, or model-quality fix; post-commit failures belong
  to the client; large text/tool output is not shrunk; historical images lose visual context.
- **Not claimed:** live success until the user confirms a normal turn after restart.

## 11. What this does not fix (state this plainly)

- It does not create server capacity, improve model quality, raise quota, or change routing.
- It is a stopgap: it suppresses the interruption, not the cause. The other half is free — shorter
  conversations, fewer unused skills/plugins/memory.
- If the client ignores `openai_base_url` or cannot fall back from WebSocket to HTTP/SSE, the relay
  is not in the path; report that instead of claiming success.
- Failures after the first output token are the client's, not the relay's; the relay will not replay
  committed output.
- The cloud executor is not in the relay's path.
- `--image-budget` is image bytes, not total request bytes. A 27 MB text/tool-output body is still
  27 MB and is re-sent on every retry. Only simple data-URL PNG/JPEG/WebP images are rewritten; GIF,
  SVG, `http(s)` URLs, EXIF/ICC/transparency preservation are not handled.

## 12. Repo development and releases

Contributor rules (TOML splicing, uninstall ordering, Windows launcher/no-console-window rules,
watchdog launch via WMI, release zip building) are in [docs/contributing.md](docs/contributing.md).
Tests: `python -m unittest discover -s tests`.

The Windows installer test `test_install_selects_a_python_under_a_non_ascii_directory` is known to
fail on this checkout because the generated launcher stores a mangled non-ASCII state path. It is
pre-existing and unrelated to the relay; report it as a known failure rather than "all tests pass".

## 13. Attribution and license

This is a standalone build of [NewBeeM4n/codex-overload-fix](https://github.com/NewBeeM4n/codex-overload-fix)
(MIT), including the December 9, 2026 silent-drop fix and the December 10, 2026 image-budget and
path-normalization additions. Original copyright notices are retained in `LICENSE`. Not affiliated
with OpenAI.

Do not add promotion, donation, or contact-collection content to user-facing docs. License: MIT.