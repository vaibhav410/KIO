"use client";

import { useMutation, useQuery } from "@tanstack/react-query";
import { GitPullRequest, Loader2, Play } from "lucide-react";
import { useRouter } from "next/navigation";
import { useEffect, useState } from "react";

import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import { Notice } from "@/components/ui/notice";
import { ApiError } from "@/lib/api";
import type { Job, Pull, Repository } from "@/lib/types";
import { useApi } from "@/lib/use-api";
import { formatRelative } from "@/lib/utils";

const statusTone: Record<string, "neutral" | "info" | "success" | "warning"> = {
  draft: "info",
  approved: "success",
  posted: "success",
  rejected: "neutral",
};

/** Pick an analyzed repo -> pick an open PR -> queue a review draft -> poll -> open it. */
export function NewReviewPanel({ repos, initialRepoId }: { repos: Repository[]; initialRepoId?: string }) {
  const { request } = useApi();
  const router = useRouter();
  const analyzed = repos.filter((r) => r.analysis_status === "done");
  const [repoId, setRepoId] = useState(initialRepoId && analyzed.some((r) => r.id === initialRepoId) ? initialRepoId : (analyzed[0]?.id ?? ""));
  const [jobId, setJobId] = useState<string | null>(null);
  const [pending, setPending] = useState<number | null>(null);
  const [error, setError] = useState<string | null>(null);

  const pulls = useQuery({
    queryKey: ["pulls", repoId],
    queryFn: () => request<Pull[]>(`/api/repos/${repoId}/pulls`),
    enabled: Boolean(repoId),
  });

  const start = useMutation({
    mutationFn: (pr_number: number) => request<Job>("/api/pr/review", { method: "POST", body: { repo_id: repoId, pr_number } }),
    onMutate: (n) => {
      setPending(n);
      setError(null);
    },
    onSuccess: (job) => {
      if (job.status === "done" && job.result?.review_id) router.push(`/reviews/${job.result.review_id as string}`);
      else if (job.status === "failed") {
        setError(job.error ?? "Review failed");
        setPending(null);
      } else setJobId(job.id);
    },
    onError: (err) => {
      setError(err instanceof ApiError ? err.message : "Could not start the review.");
      setPending(null);
    },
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
    const j = job.data;
    if (!j) return;
    if (j.status === "done" && j.result?.review_id) router.push(`/reviews/${j.result.review_id as string}`);
    else if (j.status === "failed") {
      setError(j.error ?? "Review failed");
      setJobId(null);
      setPending(null);
    }
  }, [job.data, router]);

  if (analyzed.length === 0) {
    return (
      <Notice tone="info" title="Analyze a repository first">
        Reviews read from the stored repository graph. Open a repository and click Analyze - it takes under a minute.
      </Notice>
    );
  }

  return (
    <section className="rounded-card border border-line bg-card">
      <div className="flex flex-wrap items-center justify-between gap-3 border-b border-line px-5 py-4">
        <div>
          <h2 className="text-[15px] font-semibold text-ink">New review</h2>
          <p className="text-[13px] text-ink-muted">Every review is a draft until you approve it. Nothing is posted to GitHub automatically.</p>
        </div>
        <select
          value={repoId}
          onChange={(e) => setRepoId(e.target.value)}
          aria-label="Repository"
          className="h-8 w-full min-w-0 max-w-full rounded-control border border-line bg-surface px-2 font-mono text-[13px] text-ink sm:w-auto sm:max-w-[18rem]"
        >
          {analyzed.map((r) => (
            <option key={r.id} value={r.id}>{r.full_name}</option>
          ))}
        </select>
      </div>
      <div className="px-5 py-4">
        {error ? <Notice tone="danger" title="Review failed" className="mb-3">{error}</Notice> : null}
        {pulls.isPending ? (
          <p className="py-6 text-center text-sm text-ink-muted">Loading open pull requests…</p>
        ) : pulls.error ? (
          <Notice tone="danger">{pulls.error instanceof ApiError ? pulls.error.message : "Could not load pull requests."}</Notice>
        ) : pulls.data && pulls.data.length === 0 ? (
          <p className="py-6 text-center text-sm text-ink-muted">No open pull requests in this repository.</p>
        ) : (
          <ul className="divide-y divide-line rounded-control border border-line">
            {pulls.data?.map((p) => (
              <li key={p.number} className="flex flex-wrap items-center gap-3 px-4 py-3">
                <GitPullRequest className="size-4 text-ink-muted" aria-hidden />
                <div className="min-w-0 flex-1">
                  <a href={p.html_url ?? "#"} target="_blank" rel="noreferrer" className="text-sm font-medium text-ink hover:text-primary">
                    #{p.number} {p.title}
                  </a>
                  <p className="font-mono text-[11px] text-ink-muted">
                    {p.author ? `@${p.author} · ` : ""}{p.head_sha?.slice(0, 7)} · updated {formatRelative(p.updated_at)}{p.draft ? " · draft PR" : ""}
                  </p>
                </div>
                {p.latest_review_status ? (
                  <Button variant="ghost" size="sm" onClick={() => router.push(`/reviews/${p.latest_review_id}`)}>
                    <Badge tone={statusTone[p.latest_review_status] ?? "neutral"}>{p.latest_review_status}</Badge> open
                  </Button>
                ) : null}
                <Button size="sm" loading={pending === p.number} disabled={pending !== null} onClick={() => start.mutate(p.number)}>
                  {pending === p.number ? (job.data?.message ?? "queued") : (<><Play className="size-3.5" aria-hidden /> {p.latest_review_status ? "Re-review" : "Review"}</>)}
                </Button>
              </li>
            ))}
          </ul>
        )}
        {jobId && !job.data ? <p className="mt-3 flex items-center gap-2 text-[12px] text-ink-muted"><Loader2 className="size-3 animate-spin" aria-hidden /> queued</p> : null}
      </div>
    </section>
  );
}
