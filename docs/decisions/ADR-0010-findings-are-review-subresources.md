# ADR-0010: Findings are sub-resources of a review, not a separate `POST /api/pr/issues` call

- **Status:** Accepted
- **Date:** 2026-09-07
- **Deviates from:** SRS FR-C6 / §5, which names `POST /api/pr/issues` as the issue-detection
  endpoint
- **Affects:** `api/pr.py`, `services/review_service.py`, `frontend/src/lib/api.ts`

## Context

The SRS lists three separate AI endpoints for a pull request: `POST /api/pr/context` (FR-C5),
`POST /api/pr/review` (FR-C1) and `POST /api/pr/issues` (FR-C6). Written that way, detection is a
second call over the same diff.

Once the review pipeline existed, that split turned out to cost real money and real time on the
free tier. A review call and an issues call over the same PR retrieve the same context, spend the
same token budget twice, and - because Groq's free tier is 8000 tokens per minute (ADR-0005) - a
second call is a second chance to be rate-limited. Worse, the two calls can disagree: the review
summary could describe problems the findings list does not contain, and a reader has no way to
tell which is authoritative.

## Decision

1. **One AI call produces both.** `POST /api/pr/review` (and `POST /api/repos/{id}/review` for a
   repository with no PR) returns a review draft *and* the structured findings, from a single
   prompt whose schema contains both (`ReviewOutput`). The findings are what the summary is about,
   by construction.
2. **Findings are read and triaged as sub-resources:**
   - `GET /api/pr/{review_id}/findings` - the structured findings for a review
   - `GET /api/pr/{review_id}/files` - the reviewed source with each finding's exact line range
   - `PATCH /api/pr/{review_id}/findings/{finding_id}` - triage state for one finding
3. **The FR-C6 contract is otherwise unchanged.** Every field the SRS requires - severity
   (HIGH/MEDIUM/LOW, plus CRITICAL/INFO), `issue_type`, `file_path`, line range, explanation
   covering what/where/why/impact, and the `needs_verification` flag of FR-C7 - is present on each
   finding and validated by Pydantic.
4. **No `POST /api/pr/issues` route exists.** Adding an alias that re-runs detection would
   reintroduce exactly the cost and divergence this decision avoids.

## Consequences

- FR-C6's acceptance criteria are testable and tested against the review endpoints
  (`tests/test_review_api.py`, `tests/test_inline_findings.py`); only the URL differs from §5.
- Halves the token spend and the rate-limit exposure of reviewing one PR.
- A future caller that genuinely wants findings without a stored review would need a new endpoint;
  no such caller exists in v1.0, and the OSS explorer does not review diffs at all.
- OpenAPI is the contract of record for clients; SRS §5 is amended by this ADR on this one route.
