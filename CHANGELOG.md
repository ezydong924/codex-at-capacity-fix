# Changelog

## 2026-12-10 — image budget, path normalization, reusable profile

### Added

- `--image-budget BYTES` (default `0`, off) for `/responses`: historical images become text markers;
  current-turn images are recompressed to JPEG (`--image-max-edge 1280`, `--image-quality 85`,
  `--image-min-bytes 65536`). Optional Pillow; without it, historical images are still replaced.
- `/v1` path normalization for a Codex upstream: a leading `/v1` and a duplicated
  `/backend-api/codex` are stripped before forwarding. Enabled only when `--upstream` ends with
  `/backend-api/codex`.
- `--max-attempts`, `--total-budget`, `--retry-after-cap`, and `--image-budget` options on the
  macOS/Linux installers, with validation; Windows already exposed them.
- Verifier scenarios for path normalization and historical-image replacement (five total).

### Fixed

- `rewrite_request_body` no longer raises `AttributeError` on non-object JSON (`[]`, `"x"`, `123`);
  the body is passed through.
- `analyze` no longer assumes dict input items; non-object JSON is logged as
  `analyze-skipped(non-object-json)` instead of dropping the connection.
- Image-free requests skip JSON parsing and re-serialization even when `--image-budget` is enabled.

### Changed

- The documented measured profile is `60` attempts, `600` s budget, `15` s `Retry-After` cap, and
  `1048576` bytes of image budget. Defaults stay conservative (`30/300/30`, image budget off);
  the README and AGENTS state the extra load and context-loss tradeoffs.
- Installer `Documentation=` points at this standalone repository.

### Verified

- Offline verifier: 5/5 scenarios PASS.
- Relay suite: 85 tests, 81 passed, 3 skipped, 1 known pre-existing failure
  (`test_install_selects_a_python_under_a_non_ascii_directory`; the launcher mangles a non-ASCII
  state path and does not select the interpreter under that path).
- Live observations from 2026-12-10: 6 image-budget events, 186 images dropped and 8 compressed,
  image bytes 12,653,322 → 1,295,932; one body 21,988,263 → 6,839,205 before attempt 1 succeeded;
  `/v1/models` 404 → 401; non-object JSON connection drop → 401.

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