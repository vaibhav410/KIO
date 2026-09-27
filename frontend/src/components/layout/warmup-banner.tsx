"use client";

import { useEffect, useState } from "react";

import { API_URL } from "@/lib/api";
import type { Health } from "@/lib/types";

type State = "idle" | "waking" | "degraded" | "down";

const SLOW_AFTER_MS = 2_500; // Neon + Upstash round trips make a normal /healthz ~1-2s
const PROBE_TIMEOUT_MS = 20_000;
const RETRY_MS = [3_000, 5_000, 8_000, 13_000, 20_000]; // backoff, then steady 20s

/**
 * NFR-13: free-tier cold starts (Render sleeps after idle) are surfaced as a warm-up state,
 * never as a dead end. The probe keeps retrying with backoff until the backend answers, so a
 * backend restart clears the banner by itself - no page reload needed.
 */
export function WarmupBanner({ className = "border-b" }: { className?: string }) {
  const [state, setState] = useState<State>("idle");
  const [attempt, setAttempt] = useState(0);

  useEffect(() => {
    let cancelled = false;
    const controller = new AbortController();
    const slowTimer = window.setTimeout(() => {
      if (!cancelled) setState((s) => (s === "idle" ? "waking" : s));
    }, SLOW_AFTER_MS);
    const hardTimeout = window.setTimeout(() => controller.abort(), PROBE_TIMEOUT_MS);
    let retryTimer: number | undefined;

    fetch(`${API_URL}/healthz`, { signal: controller.signal, cache: "no-store" })
      .then(async (res) => {
        const body = (await res.json().catch(() => null)) as Health | null;
        if (cancelled) return;
        if (body?.status === "degraded" || res.status === 503) {
          setState("degraded");
          retryTimer = window.setTimeout(() => setAttempt((a) => a + 1), RETRY_MS[Math.min(attempt, RETRY_MS.length - 1)]);
        } else {
          setState("idle");
        }
      })
      .catch(() => {
        if (cancelled) return;
        setState("down");
        retryTimer = window.setTimeout(() => setAttempt((a) => a + 1), RETRY_MS[Math.min(attempt, RETRY_MS.length - 1)]);
      })
      .finally(() => {
        window.clearTimeout(slowTimer);
        window.clearTimeout(hardTimeout);
      });

    return () => {
      cancelled = true;
      controller.abort();
      window.clearTimeout(slowTimer);
      window.clearTimeout(hardTimeout);
      if (retryTimer) window.clearTimeout(retryTimer);
    };
  }, [attempt]);

  if (state === "idle") return null;

  /** A deployed backend is never something the visitor can start themselves. */
  const isLocal = /^https?:\/\/(localhost|127\.0\.0\.1|\[::1\])(:|$)/.test(API_URL);

  const copy: Record<Exclude<State, "idle">, { text: string; cls: string }> = {
    waking: {
      text: "Waking up the KIO backend - first request after idle can take up to a minute.",
      cls: "bg-primary-soft text-primary border-primary/20",
    },
    degraded: {
      text: "KIO is running in a degraded state - a dependency is recovering. Retrying automatically.",
      cls: "bg-warning-soft text-sev-medium border-sev-medium/20",
    },
    down: {
      // "start it with start-kio.cmd" is only useful to someone running KIO on their own
      // machine; a deployed user has no such script and the free instance is simply asleep.
      text: isLocal
        ? `Cannot reach the KIO backend at ${API_URL}. Retrying automatically - start it with start-kio.cmd if it is not running.`
        : "Cannot reach the KIO backend. It may be waking from idle, which can take up to a minute. Retrying automatically.",
      cls: "bg-danger-soft text-sev-high border-sev-high/20",
    },
  };
  const { text, cls } = copy[state];

  return (
    <div role="status" className={`${className} px-4 py-2 text-center text-[13px] font-medium ${cls}`}>
      {text}
    </div>
  );
}
