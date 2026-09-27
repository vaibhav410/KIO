"use client";

import { useQuery } from "@tanstack/react-query";
import { ExternalLink, FileDiff, GitMerge, GitPullRequest, GitPullRequestClosed } from "lucide-react";
import Link from "next/link";
import { useState } from "react";

import { RunReviewButton } from "@/components/pulls/run-review-button";
import { DeploymentChecks } from "@/components/pulls/deployment-checks";
import { Badge } from "@/components/ui/badge";
import { Notice } from "@/components/ui/notice";
import { ApiError } from "@/lib/api";
import type { ContextResult, PullDetail } from "@/lib/types";
import { useApi } from "@/lib/use-api";
import { formatRelative } from "@/lib/utils";

const statusTone: Record<string, "success" | "danger" | "warning" | "neutral"> = { added: "success", removed: "danger", modified: "warning", renamed: "neutral" };
const reviewTone: Record<string, "info" | "success" | "neutral"> = { draft: "info", approved: "success", posted: "success", rejected: "neutral" };

/** PR visualizer: state, diff stats, changed files, and the related context KIO would read. */
export function PrDetail({ pr }: { pr: PullDetail }) {
  const { request } = useApi();
  const [error, setError] = useState<string | null>(null);
  const analyzed = pr.analysis_status === "done";

  const ctx = useQuery({
    queryKey: ["pr-context", pr.repo_id, pr.number],
    queryFn: () => request<ContextResult>("/api/pr/context", { method: "POST", body: { repo_id: pr.repo_id, pr_number: pr.number } }),
    enabled: analyzed,
    staleTime: 60_000,
    retry: false,
  });

  const total = Math.max(1, pr.additions + pr.deletions);
  const StateIcon = pr.merged ? GitMerge : pr.state === "closed" ? GitPullRequestClosed : GitPullRequest;
  const stateLabel = pr.merged ? "merged" : pr.state === "closed" ? "closed" : pr.draft ? "draft" : "open";
  const stateTone = pr.merged ? "primary" : pr.state === "closed" ? "danger" : pr.draft ? "neutral" : "success";

  return (
    <div className="space-y-4">
      {error ? <Notice tone="danger">{error}</Notice> : null}

      {/* header strip */}
      <div className="flex flex-wrap items-center gap-3 rounded-card border border-line bg-card px-5 py-4">
        <StateIcon className="size-5 text-ink-muted" aria-hidden />
        <Badge tone={stateTone}>{stateLabel}</Badge>
        <span className="font-mono text-[12px] text-ink-muted">
          {pr.base_ref ?? "base"} ← {pr.head_ref ?? pr.head_sha?.slice(0, 7)}
        </span>
        <span className="font-mono text-[12px]">
          <span className="text-success">+{pr.additions}</span> <span className="text-sev-high">−{pr.deletions}</span>
          <span className="text-ink-muted"> · {pr.changed_files} files</span>
        </span>
        <span className="text-[12px] text-ink-muted">{pr.author ? `@${pr.author} · ` : ""}updated {formatRelative(pr.updated_at)}</span>
        <span className="ml-auto flex items-center gap-2">
          {pr.latest_review_status ? (
            <Link href={`/reviews/${pr.latest_review_id}`}>
              <Badge tone={reviewTone[pr.latest_review_status] ?? "neutral"}>review {pr.latest_review_status}</Badge>
            </Link>
          ) : null}
          {analyzed ? (
            <RunReviewButton repoId={pr.repo_id} prNumber={pr.number} label={pr.latest_review_status ? "Re-review" : "Review with KIO"} size="md" onError={setError} />
          ) : (
            <Link href={`/repos/${pr.repo_id}`} className="inline-flex h-9 items-center rounded-control border border-line px-4 text-sm font-medium text-ink hover:bg-white/5">
              Analyze repository first
            </Link>
          )}
        </span>
      </div>

      <DeploymentChecks
        headSha={pr.head_sha}
        reviewId={pr.latest_review_id}
        reviewStatus={pr.latest_review_status}
      />

      {/* diff bar */}
      <div className="flex h-1.5 overflow-hidden rounded bg-line">
        <span className="bg-success" style={{ width: `${(pr.additions / total) * 100}%` }} />
        <span className="bg-sev-high" style={{ width: `${(pr.deletions / total) * 100}%` }} />
      </div>

      <div className="grid gap-4 lg:grid-cols-[1.2fr_1fr]">
        {/* files */}
        <section className="overflow-hidden rounded-card border border-line bg-card">
          <p className="eyebrow flex items-center gap-2 border-b border-line px-5 py-3 text-ink-muted">
            <FileDiff className="size-3.5" aria-hidden /> Changed files · {pr.files.length}
          </p>
          <ul className="max-h-[520px] divide-y divide-line overflow-auto">
            {pr.files.map((f) => {
              const t = Math.max(1, f.additions + f.deletions);
              return (
                <li key={f.path} className="grid grid-cols-[minmax(0,1fr)_auto] items-center gap-x-3 gap-y-1 px-5 py-2 sm:grid-cols-[minmax(0,1fr)_auto_80px]">
                  <span className="truncate font-mono text-[12px] text-ink">{f.path}</span>
                  <Badge tone={statusTone[f.status] ?? "neutral"}>{f.status}</Badge>
                  <span className="col-span-2 flex items-center gap-1 font-mono text-[11px] sm:col-span-1">
                    <span className="text-success">+{f.additions}</span>
                    <span className="text-sev-high">−{f.deletions}</span>
                    <span className="ml-1 flex h-1 w-8 overflow-hidden rounded bg-line">
                      <span className="bg-success" style={{ width: `${(f.additions / t) * 100}%` }} />
                      <span className="bg-sev-high" style={{ width: `${(f.deletions / t) * 100}%` }} />
                    </span>
                  </span>
                </li>
              );
            })}
          </ul>
        </section>

        {/* related context */}
        <section className="rounded-card border border-line bg-card">
          <p className="eyebrow border-b border-line px-5 py-3 text-ink-muted">What KIO reads for this PR</p>
          <div className="px-5 py-4 text-sm">
            {!analyzed ? (
              <p className="text-ink-muted">Analyze the repository to see the tests, importers and models KIO will pull in as evidence.</p>
            ) : ctx.isPending ? (
              <p className="text-ink-muted">Computing context from the repository graph…</p>
            ) : ctx.error ? (
              <Notice tone="warning">{ctx.error instanceof ApiError ? ctx.error.message : "Context unavailable."}</Notice>
            ) : ctx.data ? (
              <div className="space-y-3">
                <p className="font-mono text-[11px] text-ink-muted">
                  quality {ctx.data.context_quality} · {ctx.data.budget.total_request_tokens} tokens planned · {ctx.data.candidates.length} related files
                </p>
                <ul className="space-y-1">
                  {ctx.data.candidates.slice(0, 16).map((c) => (
                    <li key={c.path} className="flex items-center gap-2 font-mono text-[12px]">
                      <span className="h-3 w-12 overflow-hidden rounded bg-line">
                        <span className="block h-full bg-primary" style={{ width: `${c.weight * 100}%` }} />
                      </span>
                      <span className="truncate text-ink">{c.path}</span>
                      <span className="ml-auto shrink-0 text-ink-muted">{c.reason}</span>
                    </li>
                  ))}
                </ul>
                {ctx.data.changed.some((c) => c.symbols.length) ? (
                  <div>
                    <p className="eyebrow mb-1 text-ink-muted">Touched symbols</p>
                    <p className="font-mono text-[12px] text-ink">
                      {ctx.data.changed.flatMap((c) => c.symbols.map((s) => `${s.kind} ${s.name}`)).slice(0, 12).join(" · ")}
                    </p>
                  </div>
                ) : null}
              </div>
            ) : null}
          </div>
        </section>
      </div>

      {pr.body ? (
        <section className="rounded-card border border-line bg-card px-5 py-4">
          <p className="eyebrow mb-2 text-ink-muted">Description</p>
          <pre className="whitespace-pre-wrap font-sans text-sm leading-6 text-ink">{pr.body}</pre>
        </section>
      ) : null}

      {pr.html_url ? (
        <a href={pr.html_url} target="_blank" rel="noreferrer" className="inline-flex items-center gap-1 text-sm text-primary hover:underline">
          Open on GitHub <ExternalLink className="size-3.5" aria-hidden />
        </a>
      ) : null}
    </div>
  );
}
