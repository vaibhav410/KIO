"use client";

import { useMutation, useQuery } from "@tanstack/react-query";
import { GitMerge, GitPullRequest, GitPullRequestClosed, Link2, RefreshCw } from "lucide-react";
import Link from "next/link";
import { useState } from "react";

import { RunReviewButton } from "@/components/pulls/run-review-button";
import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import { Notice } from "@/components/ui/notice";
import { ApiError } from "@/lib/api";
import type { PullInbox, PullItem } from "@/lib/types";
import { useApi } from "@/lib/use-api";
import { formatRelative } from "@/lib/utils";

type State = "open" | "all";
type Scope = "all" | "connected" | "github";

const reviewTone: Record<string, "info" | "success" | "neutral"> = { draft: "info", approved: "success", posted: "success", rejected: "neutral" };

function StateIcon({ p }: { p: PullItem }) {
  if (p.merged) return <GitMerge className="size-4 text-primary" aria-label="merged" />;
  if (p.state === "closed") return <GitPullRequestClosed className="size-4 text-sev-high" aria-label="closed" />;
  return <GitPullRequest className={`size-4 ${p.draft ? "text-ink-muted" : "text-success"}`} aria-label={p.draft ? "draft" : "open"} />;
}

/** Every PR KIO can see: connected repos + PRs involving you anywhere on GitHub. */
export function PullInboxView({ initial }: { initial: PullInbox }) {
  const { request } = useApi();
  const [state, setState] = useState<State>("open");
  const [scope, setScope] = useState<Scope>("all");
  const [error, setError] = useState<string | null>(null);

  const inbox = useQuery({
    queryKey: ["pulls", state, scope],
    queryFn: () => request<PullInbox>(`/api/pulls?state=${state}&scope=${scope}`),
    initialData: state === "open" && scope === "all" ? initial : undefined,
    staleTime: 30_000,
  });

  const connect = useMutation({
    mutationFn: (full_name: string) => request<{ id: string }>("/api/pulls/connect", { method: "POST", body: { full_name } }),
    onSuccess: () => inbox.refetch(),
    onError: (e) => setError(e instanceof ApiError ? e.message : "Could not connect repository."),
  });

  const data = inbox.data;
  const items = data?.items ?? [];
  const counts = {
    open: items.filter((p) => p.state === "open").length,
    merged: items.filter((p) => p.merged).length,
    closed: items.filter((p) => p.state === "closed" && !p.merged).length,
  };

  return (
    <div className="space-y-4">
      <div className="flex flex-wrap items-center gap-2">
        <Seg value={state} onChange={setState} options={[["open", "Open"], ["all", "All states"]]} />
        <Seg value={scope} onChange={setScope} options={[["all", "Everywhere"], ["connected", "Connected repos"], ["github", "My GitHub"]]} />
        <Button variant="ghost" size="sm" className="ml-auto" onClick={() => inbox.refetch()} loading={inbox.isFetching}>
          <RefreshCw className="size-3.5" aria-hidden /> Refresh
        </Button>
      </div>

      {error ? <Notice tone="danger">{error}</Notice> : null}
      {data?.github_search_error ? (
        <Notice tone="warning" title="GitHub-wide search unavailable">{data.github_search_error}. Connected repositories are still listed.</Notice>
      ) : null}

      <p className="font-mono text-[11px] text-ink-muted">
        {items.length} pull requests · {counts.open} open · {counts.merged} merged · {counts.closed} closed · {data?.connected_repos ?? 0} connected repos
      </p>

      <section className="overflow-hidden rounded-card border border-line bg-card">
        {inbox.isPending ? (
          <p className="px-5 py-8 text-center text-sm text-ink-muted">Loading pull requests from GitHub…</p>
        ) : inbox.error ? (
          <Notice tone="danger">{inbox.error instanceof ApiError ? inbox.error.message : "Could not load pull requests."}</Notice>
        ) : items.length === 0 ? (
          <p className="px-5 py-8 text-center text-sm text-ink-muted">
            No pull requests found. Switch to &ldquo;All states&rdquo; to include merged and closed ones, or{" "}
            <Link href="/repos" className="text-primary hover:underline">review a repository directly</Link> - no PR needed.
          </p>
        ) : (
          <ul className="divide-y divide-line">
            {items.map((p) => {
              const analyzed = p.analysis_status === "done";
              const href = p.repo_id ? `/pulls/${p.repo_id}/${p.number}` : null;
              return (
                <li key={`${p.repo_full_name}#${p.number}`} className="flex flex-wrap items-center gap-3 px-4 py-3">
                  <StateIcon p={p} />
                  {/* A floor on the title's width: with plain flex-1 the badge and button
                      took priority and crushed it to "feat(co..." on a phone. Below the
                      floor the actions wrap to their own line instead. */}
                  <div className="min-w-[12rem] flex-1">
                    {href ? (
                      <Link href={href} className="block truncate text-sm font-medium text-ink hover:text-primary">
                        {p.title}
                      </Link>
                    ) : (
                      <a href={p.html_url ?? "#"} target="_blank" rel="noreferrer" className="block truncate text-sm font-medium text-ink hover:text-primary">
                        {p.title}
                      </a>
                    )}
                    <p className="truncate font-mono text-[11px] text-ink-muted">
                      {p.repo_full_name}#{p.number}{p.author ? ` · @${p.author}` : ""} · updated {formatRelative(p.updated_at)}
                      {p.draft ? " · draft" : ""}{p.merged ? " · merged" : p.state === "closed" ? " · closed" : ""}
                      {!p.connected ? " · not connected" : analyzed ? "" : " · not analyzed"}
                    </p>
                  </div>
                  {p.latest_review_status ? (
                    <Link href={`/reviews/${p.latest_review_id}`}>
                      <Badge tone={reviewTone[p.latest_review_status] ?? "neutral"}>review {p.latest_review_status}</Badge>
                    </Link>
                  ) : null}
                  {!p.connected ? (
                    <Button size="sm" variant="secondary" loading={connect.isPending && connect.variables === p.repo_full_name} onClick={() => connect.mutate(p.repo_full_name)}>
                      <Link2 className="size-3.5" aria-hidden /> Connect repo
                    </Button>
                  ) : !analyzed ? (
                    <Link href={`/repos/${p.repo_id}`} className="inline-flex h-8 items-center rounded-control border border-line px-3 text-[13px] font-medium text-ink hover:bg-white/5">
                      Analyze first
                    </Link>
                  ) : (
                    <RunReviewButton repoId={p.repo_id as string} prNumber={p.number} label={p.latest_review_status ? "Re-review" : "Review"} onError={setError} />
                  )}
                </li>
              );
            })}
          </ul>
        )}
      </section>
    </div>
  );
}

function Seg<T extends string>({ value, onChange, options }: { value: T; onChange: (v: T) => void; options: [T, string][] }) {
  return (
    <div className="inline-flex rounded-control border border-line bg-surface p-0.5" role="tablist">
      {options.map(([v, label]) => (
        <button
          key={v}
          type="button"
          role="tab"
          aria-selected={value === v}
          onClick={() => onChange(v)}
          className={`h-7 rounded-[4px] px-3 text-[12px] font-medium ${value === v ? "bg-card text-ink shadow-sm" : "text-ink-muted hover:text-ink"}`}
        >
          {label}
        </button>
      ))}
    </div>
  );
}
