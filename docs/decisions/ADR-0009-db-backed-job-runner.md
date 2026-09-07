# ADR-0009: Jobs run on a database-backed in-process runner, not Redis/RQ

- **Status:** Accepted
- **Date:** 2026-09-07
- **Deviates from:** SRS FR-C4 ("Redis-backed job queue"), NFR-9 ("all long work behind Redis
  queues"), FR-E4 ("scheduled delivery runs via Redis-backed cron"), Technical Design §3.1
- **Affects:** `services/jobs.py`, `services/scheduler.py`, `api/jobs.py`, every async endpoint

## Context

The documents specify Upstash Redis + RQ for background work. Two things about the free tiers we
actually build on make that the wrong shape for v1.0:

1. **Render's free web service gives one process.** A separate RQ worker process is a second
   service, and the free plan allows only one. A worker sharing the web process is not what RQ is
   for, and gains nothing over threads.
2. **Upstash's free tier is 500K commands/month.** RQ polls; a single idle worker at RQ's default
   poll interval spends a large share of that budget doing nothing. The 24 h public cache and the
   review pipeline are the workloads Redis was meant to protect, and they are already served by
   Postgres rows.

The properties the SRS actually requires of the queue are: work returns `202` with a pollable job
id (FR-C4), jobs survive being observed across requests, a killed process does not leave a job
`running` forever, and the backend stays stateless enough to restart under load (NFR-9). None of
those require Redis specifically.

## Decision

1. **Jobs are rows in the `jobs` table.** Enqueue is an insert; status, progress, message and
   result are columns. `GET /api/jobs/{id}` reads that row, so job state survives a restart and is
   visible to any process that can reach the database.
2. **`ThreadJobRunner` executes them in a bounded thread pool** inside the API process.
   `InlineJobRunner` runs them synchronously in tests, which is why the suite needs no broker.
3. **Orphans are reconciled, not left hanging.** `JobService.reconcile_orphans()` runs at startup
   and marks jobs that were `running` when the process died as failed with `RESTART_ERROR`;
   `active_for_target` expires anything still `running` past `STALE_AFTER_SECONDS` (900). This is
   what RQ's worker heartbeat would have given us.
4. **The report scheduler ticks in-process** (`ReportScheduler`, `scheduler_tick_seconds`) and
   takes a Redis lock *when a Redis URL is configured*, so a future second instance cannot
   double-send. With no Redis configured, a single instance is the correct and only writer.
5. **The Redis seam stays.** `settings.redis_url` is still read, the scheduler still uses it for
   locking, and `JobRunner` is an interface. Moving to RQ later is swapping one implementation,
   not rewriting the callers.

## Consequences

- FR-C4's acceptance criterion is met as written ("processed via the job queue with pollable job
  status") - only the broker differs. Queue integration tests exercise the same contract.
- We lose cross-process durability of *in-flight* work: a job interrupted mid-run is failed and
  must be retried by the user, rather than being picked up by another worker. Given one process,
  there is no other worker to pick it up, so nothing is actually lost.
- NFR-9's "backend stateless" holds: all job state is in Postgres, none in process memory.
- Free-tier cost stays at zero Redis commands for job traffic (NFR-10).
- Revisit when KIO runs more than one backend instance. At that point the scheduler lock becomes
  mandatory rather than optional, and RQ becomes worth its command budget.
