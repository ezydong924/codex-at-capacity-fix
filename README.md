<br>

<h1 align="center">Codex “Selected model is at capacity” Fix</h1>

<p align="center"><strong>Stops the loop behind <code>Selected model is at capacity. Please try a different model.</code> and <code>Reconnecting… /5</code>.</strong></p>

<p align="center">A local relay that retries only before output begins, including HTTP 200 silent drops, empty <code>Content-Type</code>, and 319 s <code>Retry-After</code> hints.</p>

<p align="center"><sub>Local only &nbsp; / &nbsp; Python 3.9+ &nbsp; / &nbsp; stdlib only &nbsp; / &nbsp; Windows · macOS · Linux &nbsp; / &nbsp; MIT</sub></p>

<p align="center"><a href="#quick-start">Quick start</a> · <a href="#verify-the-fix">Verify</a> · <a href="AGENTS.md">AI runbook</a> · <a href="docs/fix-runbook.zh-CN.md">中文手册</a> · <a href="CHANGELOG.md">Changelog</a></p>

<p align="center"><a href="README.zh-CN.md">简体中文</a></p>

<br>

> This relay reduces interruptions; it cannot create server capacity or improve model quality. Read the [limitations](#limitations) before installing.

<br>

## Fix it in three steps

1. **Prove the fix offline** (no account, no network): `python tools/verify_fix.py` → `VERIFY: PASS`.
2. **Install** for your OS — `scripts/install.ps1`, `scripts/install-mac.sh`, or `scripts/install-linux.sh` — see [Quick start](#quick-start).
3. **Fully restart Codex**, open a new conversation, and retry the `/compact` or long turn that failed.

**AI agents:** follow [AGENTS.md](AGENTS.md) step by step. It is deterministic and ends with explicit success criteria. 中文：[docs/fix-runbook.zh-CN.md](docs/fix-runbook.zh-CN.md).

<br>

## Does this match your problem?

Apply this fix only when you see one or more of:

- `Selected model is at capacity. Please try a different model.` on normal turns;
- `Reconnecting… /5` loops in the middle of an answer;
- `/compact` failing with the same capacity message.

It does **not** apply to an expired login, exhausted quota, context-length errors, network failure,
or model quality complaints. Those are different failures and pass through unchanged.

Cause in one sentence: the capacity rejection arrives as an `error` event
(`code: "server_is_overloaded"`) inside an HTTP **200** SSE stream, often after a placeholder-only
prelude, so retry logic that only looks at HTTP status codes never fires.

<br>

## What this fixes

`relay/relay.py` is a single-file, stdlib-only HTTP shim on `127.0.0.1`. It sits between Codex and
the official endpoint and:

1. **Recognises the overload** — `server_is_overloaded`, `server_overloaded`,
   `service_unavailable_error`, `flex_unavailable`, `queue_full`, and HTTP 429/5xx.
2. **Retries — but only before commit.** Once output has started, later events pass through without
   a relay retry, so output is never duplicated.
3. **Handles silent drops** — an HTTP 200 with an empty `Content-Type`, a placeholder-only prelude
   (empty assistant message, reasoning item, content part), then an embedded overload event or a
   silent close. These are retried; placeholders no longer count as committed output.
4. **Caps embedded hints** — a 319–369 s `Retry-After` cannot consume the whole budget;
   `--retry-after-cap` defaults to 30 s.
5. **Stops when you stop** — if Codex cancels the turn or exits, retries are abandoned instead of
   burning quota.

Everything else is byte-transparent: request bodies (including zstd-compressed ones), auth headers,
and SSE payloads are forwarded untouched. Background and measurements:
[docs/silent-overload-streams.md](docs/silent-overload-streams.md),
[docs/findings.md](docs/findings.md).

<br>

## Verify the fix

```
python tools/verify_fix.py              # offline proof, no account or network
python tools/verify_fix.py --installed  # also print your base URL and listener reachability
```

The verifier starts the real relay against a local fake upstream that reproduces the failure: HTTP
200, empty `Content-Type`, a placeholder-only prelude, an embedded overload event with a 319 s
`Retry-After`, a silent EOF, and a post-output drop. It asserts that the relay retries the first
three without duplicating output, never replays committed output, and leaves plain JSON alone. A
final `VERIFY: PASS` with exit code 0 is the installation-independent proof; the live check is a
normal turn after a full Codex restart. Details and a decision table: [AGENTS.md](AGENTS.md).

<br>

## Quick start

<details>
<summary><strong>Windows installation</strong></summary>

```powershell
git clone https://github.com/ezydong924/codex-at-capacity-fix.git
cd codex-at-capacity-fix
powershell -ExecutionPolicy Bypass -File scripts\install.ps1
```

Options: `-Proxy http://127.0.0.1:7897` when the user has their own HTTP proxy, plus `-Port`,
`-StateDir`, `-NoConfig`, `-NoAutostart`. Use `-ExecutionPolicy Bypass` as shown; no admin rights.

The installer:

1. Locates Python 3.9+ (stdlib only).
2. Preflights `config.toml` before changing anything; if it cannot safely splice the file, it
   installs nothing and says why.
3. Registers a hidden launcher and watchdog in `HKCU\...\Run` — no console window. The launchers,
   identity key, and log live in `%USERPROFILE%\.codex-overload-fix`.
4. Waits for a signed readiness check from the intended relay (not just an open port), then points
   Codex at it by editing only this project's two entries in `config.toml`. The pre-install file is
   backed up and restored byte for byte on uninstall.

To stop, run `scripts\uninstall.ps1`.

</details>

<details>
<summary><strong>macOS installation</strong></summary>

```bash
git clone https://github.com/ezydong924/codex-at-capacity-fix.git
cd codex-at-capacity-fix
bash scripts/install-mac.sh
```

Registers a per-user LaunchAgent (`~/Library/LaunchAgents/com.codex-overload-fix.relay.plist`), no
admin rights, `KeepAlive` restarts it. Options: `--port`, `--proxy`, `--python-path`, `--state-dir`,
`--no-autostart`, `--no-config`, `--dry-run`.

```bash
bash scripts/install-mac.sh --dry-run            # inspect first
bash scripts/install-mac.sh --proxy http://127.0.0.1:7897
bash scripts/uninstall-mac.sh                    # add --purge to delete the log
```

</details>

<details>
<summary><strong>Linux installation</strong></summary>

```bash
git clone https://github.com/ezydong924/codex-at-capacity-fix.git
cd codex-at-capacity-fix
bash scripts/install-linux.sh
```

Registers a systemd `--user` service (`~/.config/systemd/user/codex-overload-fix.service`), no root,
`Restart=always`. Options: `--port`, `--proxy`, `--python-path`, `--state-dir`, `--no-autostart`,
`--no-config`, `--dry-run`, `--linger` (or `loginctl enable-linger $USER` to survive logout over
SSH). WSL2/containers without `logind` get the unit plus a manual start command.

```bash
bash scripts/uninstall-linux.sh
```

</details>

**Expected success signals on all platforms:** a verified listening relay on `127.0.0.1:8787`; a
pre-install backup `config.toml.overload-fix.<hex>.bak`; and root config entries
`model_provider = "openai"` and `openai_base_url = "http://127.0.0.1:8787"`. Then fully restart
Codex.

**Upgrading:** run the uninstaller first, then install again — an old relay cannot answer the
identity challenge, so its port is not reused.

<br>

## Configuration and uninstall

Each installer edits `~/.codex/config.toml` (Windows `%USERPROFILE%\.codex\config.toml`, or
`$CODEX_HOME/config.toml` if set) and touches only the two root entries above. Comments, key order,
CRLF and a BOM survive; it refuses rather than guesses, and install → uninstall is byte-identical.

The uninstallers restore the backup **before** stopping the relay, and refuse to stop anything if
the file no longer matches what was written. Do not purge logs or backups unless requested. Restart
Codex afterwards.

For `--no-config` / `-NoConfig`, the installer prints the snippet instead:
`model_provider = "openai"` and `openai_base_url = "http://127.0.0.1:8787"`.

<br>

## Manual start

Any OS with Python 3.9+ — no install script, no autostart:

```bash
python3 relay/relay.py --port 8787 --log relay.log --max-attempts 30 --backoff-base 1 --backoff-max 8
```

Then set the same two config entries and restart Codex.

<br>

## Optional local dashboard

```bash
python dashboard/server.py            # http://127.0.0.1:8899/
python dashboard/server.py --log "/path/to/relay.log" --minutes 120
```

It reads only the current log and shows request counts, retries, streams started, retry exhaustion,
cancellations and HTTP errors. It does not capture answers or credentials, does not expose raw logs,
and binds to loopback with Host/Origin checks. “Streams started” means forwarding began, not that the
answer completed. Stop with Ctrl+C; it is not registered at login.

<br>

## Use through a Skill

The Skill lives in `skills/codex-overload-fix/`. Keep the whole checkout intact: the Skill resolves
the project two directories above itself.

1. Install the folder with your agent's local Skill mechanism (for project skills in
   `.agents/skills`, use `.agents/skills/codex-overload-fix/`).
2. Ask: “Use the codex-overload-fix skill to diagnose my recurring Codex capacity error. Explain
   the changes before installing the relay.”
3. To install and verify: “Use the codex-overload-fix skill to install and verify the local relay.”
4. Fully restart Codex. To undo: “Use the codex-overload-fix skill to remove the relay and restore
   my configuration.”

Installing the Skill alone starts no service and changes no configuration. See
[SKILL.md](skills/codex-overload-fix/SKILL.md).

<br>

## Troubleshooting

| Symptom | Meaning | Action |
| --- | --- | --- |
| Installer: relay identity unverified / port busy | Port conflict or slow start | Stop; report that 8787 is occupied. Use `-Port`/`--port` instead of killing processes. |
| Installer: config edit refused | TOML shape it cannot safely splice | Report the message; do not hand-edit. |
| `--installed`: listener unreachable | Relay not running | Re-run installer; on Unix check `launchctl print gui/$UID/com.codex-overload-fix.relay` or `systemctl --user status codex-overload-fix`. |
| Error persists after restart | Config not loaded or upstream still rejecting | Confirm the config Codex actually reads has `openai_base_url`; check the log for retry lines. |
| Resume error: provider mismatch | Before-inference client error | More retries will not help; do not edit session files or databases. |
| One error, then a normal answer | Normal retry | Expected; no action. |

<br>

## Limitations

- **Not a quota, login or network fix.** Those errors are different and pass through unchanged.
- **Not a model-quality fix.** If the model answers worse than it used to, nothing here changes
  that. The relay turns *unusable* into *usable*; it does not make the model smarter.
- **Server-side capacity and account-level allocation are outside local software.** This project
  only retries a request the server declined.
- **Post-commit failures belong to the client.** After the first output token the relay does not
  replay committed output.
- **The client must honor `openai_base_url`** and be able to fall back from WebSocket to HTTP/SSE.
  If it does not, the relay is not in the path.
- **Small samples.** Request-size figures in the linked notes are historical observations, not a
  universal account-routing rule.
- **Account risk is not zero.** Any client that changes request timing is outside default behavior;
  the relay shares no credentials, bypasses no quota, and re-sends only a request the server already
  declined. To be conservative, lower `--max-attempts` to 10 and widen the backoff.

<br>

## Development

```
python -m unittest discover -s tests
python tools/verify_fix.py
```

Development conventions (TOML splicing, uninstall ordering, Windows launcher and watchdog rules,
release packaging) are in [docs/contributing.md](docs/contributing.md). One Windows installer test
fails on some machines with non-ASCII Python paths due to the PowerShell code page; it is unrelated
to the relay and reproducible on the upstream baseline.

<br>

## License and attribution

MIT. This is a standalone build based on
[NewBeeM4n/codex-overload-fix](https://github.com/NewBeeM4n/codex-overload-fix), including the
December 9, 2026 silent-drop fix. Original copyright notices are retained in
[LICENSE](LICENSE). Not affiliated with OpenAI. Historical upstream notes in `docs/` are reproduced
for technical context; the installers, verifier, and runbooks are maintained in this repository.