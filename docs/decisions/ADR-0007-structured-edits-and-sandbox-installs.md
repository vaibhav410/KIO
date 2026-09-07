# ADR-0007: Fixes as structured edits (diff derived), sandbox may install the repo's dependencies

- **Status:** Accepted
- **Date:** 2026-09-05
- **Affects:** AI Engine Spec v1.0 §3.5 (FixOutput), §4.1 (commands), `backend/app/ai/fix_schemas.py`,
  `backend/app/services/fixes/*`

## Context

§3.5 defines `FixOutput = { diff, affected_files, rationale }` and targets ≥ 90 % of generated diffs
applying cleanly. Models are unreliable at producing correct unified-diff hunk headers and context
lines; a hand-written diff also cannot be checked for hallucinated "current code" before it is
applied. §4.1 says exactly one command runs in the sandbox (the detected test command). Real
repositories need their dependencies installed before that command can produce meaningful results.

## Decision

1. **Structured edits, deterministic diff.** The fixer returns `edits[] = {file_path, start_line,
   end_line, original, replacement}` plus optional `new_test_files[]` (tests only) and a rationale.
   KIO verifies each `original` against the real file at the reviewed commit (whitespace-insensitive
   at line ends; a block that moved is located if it is unique, otherwise the edit is rejected),
   applies the edits, and derives the unified diff with `difflib`. The stored artifact is still a
   git-style unified diff (`FixOutput.diff` semantics preserved); `git apply --check` runs on it at
   generation time and again in the sandbox (stage 2). A rejected `original` triggers one repair
   attempt; if it still fails the fix is stored with `apply_clean=false` and can never be pushed.
2. **Dependency install is a KIO-side step, not AI output.** Before the baseline run the sandbox
   may create a venv and `pip install -r requirements*.txt` / `pip install -e .` (plus `pytest`,
   and `pytest-cov` when the command asks for coverage), or run `npm ci --ignore-scripts`. This
   executes only inside the ephemeral workspace with the same empty environment as the tests. It
   is controlled by `SANDBOX_INSTALL_DEPS` (default on; off in CI/tests) and bounded by
   `SANDBOX_INSTALL_TIMEOUT_SECONDS`. Failure to install is logged and the tests still run; an
   unparseable result yields `NEEDS_MANUAL`, never a false PASS.
3. **Verdict rules as in §4.3**, with two clarifications: any test that fails after the patch but
   was not failing at baseline is a regression (`FAIL`), including tests the fix itself added; a
   re-review that does not confirm the original issue resolved yields `PARTIAL`, and an unavailable
   re-review yields `NEEDS_MANUAL` (no evidence, no PASS).
4. **Push (ADR-0006)** re-applies the stored edits to the files at the reviewed commit at push
   time; if the repository moved and an `original` no longer matches, the push is refused with a
   "regenerate the fix" error instead of committing stale content.

## Consequences

- Apply-clean rate on the fixture matrix is 100 % for well-formed edits; hallucinated originals
  are caught before anything runs. Spec §3.5 text to be updated at the next revision.
- Sandbox runs take longer on first verification (dependency install); results are real test
  executions of the repository's own suite, twice (baseline and patched).
- `pytest` output is parsed in both normal and `-q` form; jest and vitest summaries are parsed;
  anything else is `NEEDS_MANUAL` with the raw tail kept in `verification_results.output`.
