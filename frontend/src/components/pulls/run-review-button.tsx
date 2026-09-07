"use client";

import { useMutation, useQuery } from "@tanstack/react-query";
import { Play } from "lucide-react";
import { useRouter } from "next/navigation";
import { useEffect, useState } from "react";

import { Button } from "@/components/ui/button";
import { ApiError } from "@/lib/api";
import type { Job } from "@/lib/types";
import { POLL_TIMEOUT_MESSAGE, pollExpired, pollInterval } from "@/lib/poll";
import { useApi } from "@/lib/use-api";

/** Queue a review draft for one PR, poll the job, open the workspace. Never touches GitHub. */
export function RunReviewButton({
  repoId,
  prNumber,
  endpoint,
  body,
  label = "Review",
  size = "sm",
  disabled = false,
  onError,
}: {
  repoId: string;
  prNumber?: number;
  /** Override the queue endpoint (default: POST /api/pr/review for a PR). */
  endpoint?: string;
  body?: Record<string, unknown>;
  label?: string;
  size?: "sm" | "md";
  disabled?: boolean;
  onError?: (message: string) => void;
}) {
  const { request } = useApi();
  const router = useRouter();
  const [jobId, setJobId] = useState<string | null>(null);
  const [startedAt, setStartedAt] = useState<number | null>(null);
  const [busy, setBusy] = useState(false);

  const fail = (message: string) => {
    setBusy(false);
    setJobId(null);
    setStartedAt(null);
    onError?.(message);
  };

  const start = useMutation({
    mutationFn: () =>
      request<Job>(endpoint ?? "/api/pr/review", { method: "POST", body: body ?? { repo_id: repoId, pr_number: prNumber } }),
    onMutate: () => setBusy(true),
    onSuccess: (job) => {
      if (job.status === "done" && job.result?.review_id) router.push(`/reviews/${job.result.review_id as string}`);
      else if (job.status === "failed") fail(job.error ?? "Review failed");
      else {
        setJobId(job.id);
        setStartedAt(Date.now());
      }
    },
    onError: (err) => fail(err instanceof ApiError ? err.message : "Could not start the review."),
  });

  const job = useQuery({
    queryKey: ["job", jobId],
    queryFn: () => request<Job>(`/api/jobs/${jobId}`),
    enabled: Boolean(jobId),
    refetchInterval: (q) => pollInterval(q.state.data?.status, startedAt),
  });

  useEffect(() => {
    const j = job.data;
    if (!j) {
      if (pollExpired(startedAt)) fail(POLL_TIMEOUT_MESSAGE);
      return;
    }
    if (j.status === "done" && j.result?.review_id) router.push(`/reviews/${j.result.review_id as string}`);
    else if (j.status === "failed") fail(j.error ?? "Review failed");
    else if (pollExpired(startedAt)) fail(POLL_TIMEOUT_MESSAGE);
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [job.data, startedAt]);

  return (
    <Button size={size} loading={busy} disabled={disabled} onClick={() => start.mutate()}>
      {busy ? (job.data?.message ?? "queued") : (<><Play className="size-3.5" aria-hidden /> {label}</>)}
    </Button>
  );
}
