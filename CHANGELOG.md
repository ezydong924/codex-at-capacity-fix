# Changelog

## 2026-12-09 — standalone build: silent-drop fix, verifier, AI runbook

Based on [NewBeeM4n/codex-overload-fix](https://github.com/NewBeeM4n/codex-overload-fix) (MIT).

### Fixed

- Retry capacity errors that arrive after an HTTP 200 with an **empty `Content-Type`** and a
  placeholder-only prelude (empty assistant message, reasoning item, content part).
- Treat a **pre-output silent EOF** as retryable instead of forwarding a dead stream.
- Defer placeholder events so they no longer commit the response.
- Honor the embedded `Retry-After` hint but **cap it** with `--retry-after-cap` (default 30 s) so one
  319–369 s hint cannot consume the whole retry budget.

### Added

- `tools/verify_fix.py` — offline end-to-end proof: real relay against a fake upstream that
  reproduces hidden overload + silent EOF + post-commit drop; prints `VERIFY: PASS`/`FAIL` and exits
  non-zero on failure. `--installed` reports the configured base URL and listener reachability.
- `docs/fix-runbook.zh-CN.md` — Chinese fix runbook mirroring `AGENTS.md`.
- `AGENTS.md` rewritten as a deterministic AI runbook (scope, safety, repository map, install,
  verify, decision table, success criteria, reporting template).
- `llms.txt` — machine-readable index for AI tools: canonical instructions, proof commands, hard
  constraints, and key files.
- README sections "For AI agents and coding assistants" / "面向 AI 代理与编程助手" — fixed reading
  order, authorization and verification steps, and honest reporting rules.
- `docs/contributing.md` — contributor conventions moved out of `AGENTS.md`.

### Verified

- Relay suite: `python -m unittest discover -s tests` (one pre-existing Windows installer test
  fails on non-ASCII Python paths with the PowerShell code page; unrelated and reproducible on the
  upstream baseline).
- Offline verifier: 3/3 scenarios PASS, including a 319 s hint capped, 3 upstream attempts, and
  delivered output.

## Earlier history

See the upstream project's releases and commit history for v1.0.0 through v1.5.x, the large
tool-echo behavior change, and the capacity measurement data.