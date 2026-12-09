# Contributing

This is a standalone build of [NewBeeM4n/codex-overload-fix](https://github.com/NewBeeM4n/codex-overload-fix)
(MIT), including the December 9, 2026 silent-drop fix. Bug reports and patches for this build go to
this repository's issues; upstream data (request bodies, relay logs, routing evidence) is also
valuable to the original project.

The user-facing fix procedure lives in [AGENTS.md](../AGENTS.md) and
[docs/fix-runbook.zh-CN.md](fix-runbook.zh-CN.md). This file is for people (or agents) editing the
code.

## Evidence that helps most

- **Request bodies** — `python tools/capture_server.py outdir 18090` saves exactly what your client
  sends. Useful for confirming the size cliff on other Codex versions and platforms.
- **Relay logs** — `python tools/analyze_log.py relay.log` summarises attempts vs. size. A
  `relay.log` that contradicts the size table in the README is a finding, not a nuisance.
- **Model-routing checks** — the README lists an open question: whether a retried request can land
  on a different model than the one requested. The relay logs both `model=` (what the client sent)
  and `served=` (what the server reported). Evidence either way would close it.

## Tests

The suite is `python -m unittest discover -s tests` (stdlib only). It runs on all three platforms in
CI — the Windows job drives the real `install.ps1`/`uninstall.ps1`, the macOS and Linux jobs run it
directly (one test checks permission bits, so it is POSIX-only and skips on Windows).
`.github/workflows/windows.yml` also pins the no-console-window launcher rules.

`python tools/verify_fix.py` is the offline end-to-end proof of the fix; keep it passing.

## The installers edit `config.toml` — that is the point, and it is safe by construction

All three installers call `scripts/configure_codex.py` (Python 3.9+, stdlib only) to point Codex at
the relay, so the user never pastes a snippet. It **splices text by character span** rather than
round-tripping through a TOML writer: it locates the root `model_provider` and `openai_base_url`
statements, replaces only those, and re-parses the result before writing. Comments, key order, CRLF
and a BOM all survive, so install → uninstall is byte-identical.

It **refuses** — writing nothing at all — on anything it does not fully understand: a nested or
duplicated relay table, a relay block edited into a shape it cannot own, an unreadable file. The
installers run that check *before* creating any state, so a refusal leaves the machine untouched.

Rules if you touch it:

- **Never write `config.toml` with a TOML library.** `dumps` will reflow the file and take the user's
  comments with it. Add a case to `tests/test_configure_codex.py` for anything you change.
- **Never move the write before the check.** The refusal has to happen before anything is created.
- **Never reorder uninstall.** Config is restored *before* the relay is stopped; if the file no
  longer matches what was written, it stops nothing and exits non-zero, because a dead port behind a
  live Codex is worse than a relay left running.
- **`tomllib` is 3.11+.** On 3.9/3.10 the verification step degrades to a structural re-scan and says
  so. Do not "fix" that by requiring 3.11 — 3.9 is the floor the README promises.
- **`--no-config` / `-NoConfig` must keep working** and must keep printing the snippet instead.

## If you are editing the Windows launchers

**Do not "simplify" the VBS launchers into a scheduled task that runs PowerShell directly, and do
not add `-WindowStyle Hidden`.** It does not work: `conhost.exe` builds the console window at
process creation, and the flag is only parsed afterwards, so the window is visible for a few hundred
milliseconds either way (measured: 1190 ms without the flag, 253 ms with it, 0 ms via `wscript` +
`SW_HIDE`). The relay runs on a fixed interval forever, so that flash is a recurring focus steal —
enough to kick a fullscreen game out of exclusive mode.

Verify any change with `python tools\check_console_flash.py` before claiming a fix. See
`docs/windows-no-console-window.md`.

**Start the watchdog through WMI, not `Start-Process`.** A `Start-Process` child is a member of the
caller's Job Object, and any host that holds a kill-on-close job takes the watchdog — and the relay
under it — down the moment it exits. Codex's packaged host does exactly that, so the install would
report success and leave a dead port. `Invoke-CimMethod -ClassName Win32_Process -MethodName Create`
is serviced by `WmiPrvSE.exe`, so the process it creates is outside the caller's tree; and because a
WMI-created process carries no package identity, it also resolves the real `%LOCALAPPDATA%` instead
of a virtualised view of it. The plain `Start-Process` line stays as a fallback for machines where
WMI is unavailable — but a fallback install can still die with its caller, which is why the script
says so out loud.

**Do not point `config.toml` at an unverified relay.** `relay/identity.py` checks a signed nonce and the running relay version with a local key; this prevents accidental port conflicts, not hostile same-user processes. Unix installers leave config unchanged when no service is ready. The Windows state directory lives under `%USERPROFILE%`, outside LocalAppData virtualization, and `windows-autostart.ps1` uses WMI to access the real user Run key from packaged hosts.

**Do not point `config.toml` at a port that is not listening.** The installer waits up to 30 s for
the relay, and if it never comes up it removes the autostart entry again and exits non-zero without
touching the config. A config that looks installed but cannot answer is worse than no install.

## If you are cutting a release

**Build the zip with `python tools/make_release.py <tag>`, never by hand.** Both v1.0.0 and v1.1.0
were assembled manually and v1.1.0 shipped broken: whichever tool built it rewrote binary image
files as text, so CRLF became LF inside the PNG and both screenshots at the top of both READMEs were
dead in that download. Nothing noticed, because nothing compared the archive with the tree it came from. The
script now reads the file list from `git ls-tree`, the bytes from `git cat-file`, and reads the
finished zip back to compare every entry against its blob before it reports success.

Two things to know when using it:

- Add `--expect <path>` for any file the release must carry that older tags did not have. That is
  how a zip that predates a launcher gets caught instead of shipped. Every release from the one
  after v1.2.1 needs these six:

  ```
  python tools/make_release.py v1.3.0 \
      --expect scripts/configure_codex.py --expect tests/test_configure_codex.py \
      --expect scripts/install-linux.sh  --expect scripts/uninstall-linux.sh \
      --expect scripts/install-mac.sh    --expect scripts/uninstall-mac.sh
  ```

- The archive is byte-reproducible: same ref in, same sha256 out. If the hash changes between two
  builds of one tag, something is tampering with the files, and that is the bug.

The release notes carry the sha256; publish it only after `checks ok`.

## Existing OpenAI chats (v1.5.1+)

Default installation keeps built-in `openai` and sets root `openai_base_url`. Custom `openai-retry`
causes resume errors for existing OpenAI chats. Do not change chat databases or session metadata.
Preserve legacy uninstall and verified migration, including restoration of pre-legacy configuration.
WebSocket upgrades to /responses receive local HTTP 426 so Codex can fall back to HTTP/SSE. Never
forward a persistent upgrade through the ordinary HTTP reader.

## License

MIT. Fork it, vendor it, ship it inside your own tooling — no permission needed.