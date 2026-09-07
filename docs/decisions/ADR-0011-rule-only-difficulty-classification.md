# ADR-0011: Difficulty classification stays rule-only; the model writes guidance instead

- **Status:** Accepted
- **Date:** 2026-09-07
- **Deviates from:** SRS FR-C4 wording "rule-based **+ LLM assist**" in FR-F4; AI Engine Spec §3.1,
  which reserves `openai/gpt-oss-20b` for difficulty classification
- **Affects:** `services/public_repo_service.py` (`classify_issue`), `services/contributions/`

## Context

FR-F4 asks that each open issue be classified beginner / intermediate / advanced "rule-based +
LLM assist", with an acceptance bar of ≥ 80% agreement against a labelled set. FR-F6 asks for
step-by-step guidance per issue.

Three things argued against spending model calls on the classification:

1. **The explorer is unauthenticated and analyses up to 50 issues per repository.** One
   classification call per issue is 50 model calls for a single anonymous page view - trivially
   abusable, and far outside the free-tier budget (NFR-10) that the 24 h cache exists to protect.
2. **The rules already carry most of the signal.** Maintainers label these issues themselves:
   `good first issue`, `help wanted`, `documentation` on one end; `architecture`, `performance`,
   `security` on the other. `classify_issue` reads those labels first, then title shape and body
   length. That is a transparent, reproducible ordering a visitor can argue with.
3. **NFR-12 wants transparency.** A rule can show its reason ("labelled as a beginner-friendly
   issue"); a model's judgement on a one-line issue cannot be audited by the reader, and would be
   a fresh source of the false confidence R-1 warns about.

## Decision

1. **`classify_issue` is pure and deterministic** - labels, then title keywords, then body length.
   Every opportunity carries the `reason` that decided it, and the UI shows it.
2. **No LLM call participates in difficulty or skill tagging.** Both are derived from the issue's
   own labels and text.
3. **The model's budget goes to FR-F6 instead**, where it earns its cost: one guidance document
   per issue the visitor actually opens, cached on the opportunity row, with the six-step plan
   itself still built deterministically from the repository structure so guidance survives an LLM
   outage.
4. **The ≥ 80% agreement bar still applies** and is measured against the labelled fixture set in
   `tests/test_public_explorer.py`; it is a property of the rules, not of a model.

## Consequences

- FR-F4 is met without the "LLM assist" clause; classification is cheaper, instant, and explains
  itself. Repeat visitors get identical labels, which they would not from a model at temperature.
- A subtle issue with no helpful labels and a short body lands in `intermediate` by default. That
  is a known, visible failure mode rather than a confident wrong answer.
- If the labelled set later shows the rules below 80%, the first move is better rules (more label
  vocabularies, path hints), and only then a model tie-breaker for the `intermediate` bucket -
  which is where a call would actually buy something.
