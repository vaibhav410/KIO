"use client";

import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { Loader2, Play, RefreshCw, Trash2 } from "lucide-react";
import Link from "next/link";
import { useRouter } from "next/navigation";
import { useEffect, useState } from "react";

import { Button } from "@/components/ui/button";
import { ApiError } from "@/lib/api";
import type { Job, Repository } from "@/lib/types";
import { useApi } from "@/lib/use-api";

/** Analyze / re-analyze with job polling (FR-B1/B2, async 202 contract). */
export function AnalyzeButton({ repo, size = "sm" }: { repo: Repository; size?: "sm" | "md" }) {
  const { request } = useApi();
  const router = useRouter();
  const [jobId, setJobId] = useState<string | null>(null);
  const [error, setError] = useState<string | null>(null);

  const start = useMutation({
    mutationFn: () => request<Job>(`/api/repos/${repo.id}/analyze`, { method: "POST" }),
    onSuccess: (job) => {
      setError(null);
      if (job.status === "done" || job.status === "failed") router.refresh();
      else setJobId(job.id);
    },
    onError: (err) => setError(err instanceof ApiError ? err.message : "Could not start analysis."),
  });

  const job = useQuery({
    queryKey: ["job", jobId],
    queryFn: () => request<Job>(`/api/jobs/${jobId}`),
    enabled: Boolean(jobId),
    refetchInterval: (q) => {
      const s = q.state.data?.status;
      return s === "done" || s === "failed" ? false : 1000;
    },
  });

  useEffect(() => {
    const s = job.data?.status;
    if (s === "done" || s === "failed") {
      setJobId(null);
      router.refresh();
    }
  }, [job.data?.status, router]);

  const busy = start.isPending || Boolean(jobId) || repo.analysis_status === "running" || repo.analysis_status === "queued";
  const label = repo.analysis_status === "done" ? "Re-analyze" : "Analyze";

  return (
    <div className="flex flex-col items-end gap-1">
      <Button
        variant={repo.analysis_status === "done" ? "secondary" : "primary"}
        size={size}
        loading={busy}
        onClick={() => start.mutate()}
        title="Builds the graph of files, symbols, imports and tests"
      >
        {busy ? (
          <>{job.data?.message ?? "queued"}{job.data ? ` · ${job.data.progress}%` : ""}</>
        ) : (
          <>
            {repo.analysis_status === "done" ? <RefreshCw className="size-3.5" aria-hidden /> : <Play className="size-3.5" aria-hidden />}
            {label}
          </>
        )}
      </Button>
      {error ? <span className="text-[11px] text-sev-high">{error}</span> : null}
    </div>
  );
}

export function RepoActions({ repo }: { repo: Repository }) {
  const { request } = useApi();
  const router = useRouter();
  const queryClient = useQueryClient();

  const remove = useMutation({
    mutationFn: () => request<void>(`/api/repos/${repo.id}`, { method: "DELETE" }),
    onSuccess: () => {
      void queryClient.invalidateQueries({ queryKey: ["available-repos"] });
      router.refresh();
    },
  });

  return (
    <div className="flex shrink-0 flex-wrap items-center gap-2">
      {repo.analysis_status === "done" ? (
        <Button variant="secondary" size="sm" onClick={() => router.push(`/repos/${repo.id}`)}>
          View analysis
        </Button>
      ) : null}
      <AnalyzeButton repo={repo} />
      <Button
        variant="ghost"
        size="sm"
        loading={remove.isPending}
        aria-label={`Remove ${repo.full_name}`}
        onClick={() => {
          if (window.confirm(`Remove ${repo.full_name} from KIO? Nothing changes on GitHub.`)) remove.mutate();
        }}
      >
        <Trash2 className="size-4" aria-hidden />
      </Button>
      {remove.isPending ? <Loader2 className="size-4 animate-spin text-ink-muted" aria-hidden /> : null}
      <Link href={`/repos/${repo.id}`} className="sr-only">
        Open {repo.full_name}
      </Link>
    </div>
  );
}
