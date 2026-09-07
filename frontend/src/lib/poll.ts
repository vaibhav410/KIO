/** Job polling limits shared by every "start work, then watch it" button. */
export const POLL_MS = 1000;

/**
 * A poll must not run forever. The backend already fails jobs orphaned by a restart and expires
 * wedged ones, so this is the client-side belt to that braces: if a job has not reached a
 * terminal state within the deadline, stop polling and tell the user rather than spinning.
 */
export const POLL_TIMEOUT_MS = 5 * 60_000;

export function pollInterval(
  status: string | undefined,
  startedAt: number | null,
): number | false {
  if (status === "done" || status === "failed") return false;
  if (startedAt !== null && Date.now() - startedAt > POLL_TIMEOUT_MS) return false;
  return POLL_MS;
}

export function pollExpired(startedAt: number | null): boolean {
  return startedAt !== null && Date.now() - startedAt > POLL_TIMEOUT_MS;
}

export const POLL_TIMEOUT_MESSAGE =
  "This is taking longer than expected and KIO stopped waiting. The job may still finish - reload the page, or start it again.";
