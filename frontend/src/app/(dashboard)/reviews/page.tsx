import Link from "next/link";

import { PageHeader } from "@/components/layout/app-shell";
import { NewReviewPanel } from "@/components/reviews/new-review-panel";
import { Badge } from "@/components/ui/badge";
import { EmptyState } from "@/components/ui/empty-state";
import { Notice } from "@/components/ui/notice";
import { ApiError } from "@/lib/api";
import { serverApi } from "@/lib/api-server";
import type { Me, Repository, ReviewList } from "@/lib/types";
import { formatRelative } from "@/lib/utils";

export const metadata = { title: "PR reviews" };
export const dynamic = "force-dynamic";

const statusTone: Record<string, "info" | "success" | "neutral"> = { draft: "info", approved: "success", posted: "success", rejected: "neutral" };

export default async function ReviewsPage({ searchParams }: { searchParams: Promise<{ repo?: string }> }) {
  const { repo } = await searchParams;
  let me: Me;
  let repos: Repository[] = [];
  let reviews: ReviewList = { items: [], stats: { reviews: 0, findings: 0, high: 0, posted: 0, drafts: 0 } };
  try {
    me = await serverApi<Me>("/api/me");
    if (me.github) [repos, reviews] = await Promise.all([serverApi<Repository[]>("/api/repos"), serverApi<ReviewList>("/api/pr/reviews")]);
  } catch (err) {
    return (
      <>
        <PageHeader title="PR reviews" />
        <Notice tone="danger" title="Could not load reviews">{err instanceof ApiError ? err.message : "Unexpected error."}</Notice>
      </>
    );
  }
  const repoName = new Map(repos.map((r) => [r.id, r.full_name]));

  return (
    <div className="space-y-6">
      <PageHeader
        title="PR reviews"
        description={`${reviews.stats.reviews} reviews · ${reviews.stats.findings} findings (${reviews.stats.high} high) · ${reviews.stats.drafts} drafts · ${reviews.stats.posted} posted`}
      />

      {!me.github ? (
        <EmptyState title="Connect GitHub to review pull requests" description="Reviews need repository access. Login stays with Clerk; GitHub is connected separately." action={<Link href="/settings/integrations" className="text-sm font-medium text-primary hover:underline">Go to Integrations →</Link>} />
      ) : (
        <NewReviewPanel repos={repos} initialRepoId={repo} />
      )}

      <section className="overflow-hidden rounded-card border border-line bg-card">
        <p className="eyebrow border-b border-line px-5 py-3 text-ink-muted">History</p>
        {reviews.items.length === 0 ? (
          <p className="px-5 py-8 text-center text-sm text-ink-muted">No reviews yet.</p>
        ) : (
          <ul className="divide-y divide-line">
            {reviews.items.map((r) => (
              <li key={r.id} className="flex flex-wrap items-center gap-3 px-5 py-3">
                <Link href={`/reviews/${r.id}`} className="min-w-0 flex-1">
                  <span className="block truncate text-sm font-medium text-ink hover:text-primary">
                    {r.pr_number === null ? "Repo · " : `#${r.pr_number} `}{r.pr_title ?? ""}
                  </span>
                  <span className="block font-mono text-[11px] text-ink-muted">
                    {repoName.get(r.repo_id) ?? r.repo_id} · {r.head_sha?.slice(0, 7)} · {formatRelative(r.created_at)} · {r.model}
                  </span>
                </Link>
                <span className="font-mono text-[11px] text-ink-muted">
                  {r.counts.HIGH ?? 0}H · {r.counts.MEDIUM ?? 0}M · {r.counts.LOW ?? 0}L
                </span>
                <Badge tone={statusTone[r.status] ?? "neutral"}>{r.status}</Badge>
              </li>
            ))}
          </ul>
        )}
      </section>
    </div>
  );
}
