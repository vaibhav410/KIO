import { ExternalLink } from "lucide-react";
import Link from "next/link";

import { PageHeader } from "@/components/layout/app-shell";
import { ReviewWorkspace } from "@/components/reviews/review-workspace";
import { Notice } from "@/components/ui/notice";
import { ApiError } from "@/lib/api";
import { serverApi } from "@/lib/api-server";
import type { Repository, Review } from "@/lib/types";

export const dynamic = "force-dynamic";

export default async function ReviewPage({ params }: { params: Promise<{ id: string }> }) {
  const { id } = await params;
  let review: Review;
  let repo: Repository | null = null;
  try {
    review = await serverApi<Review>(`/api/pr/${id}`);
    repo = await serverApi<Repository>(`/api/repos/${review.repo_id}`).catch(() => null);
  } catch (err) {
    const e = err instanceof ApiError ? err : null;
    return (
      <>
        <PageHeader title="Review" />
        <Notice tone={e?.status === 404 ? "warning" : "danger"} title={e?.status === 404 ? "Review not found" : "Could not load review"}>
          <Link href="/reviews" className="text-primary hover:underline">Back to reviews</Link>
        </Notice>
      </>
    );
  }

  return (
    <div className="space-y-4">
      <PageHeader
        title={review.pr_number === null ? `Repository review · ${review.pr_title ?? ""}` : `#${review.pr_number} ${review.pr_title ?? ""}`}
        description={
          <span className="flex flex-wrap items-center gap-2">
            {repo ? <Link href={`/repos/${repo.id}`} className="font-mono hover:text-ink">{repo.full_name}</Link> : null}
            {review.pr_url ? (
              <a href={review.pr_url} target="_blank" rel="noreferrer" className="inline-flex items-center gap-1 hover:text-ink">
                {review.pr_number === null ? "open tree" : "open PR"} <ExternalLink className="size-3" aria-hidden />
              </a>
            ) : null}
            <span className="font-mono">head {review.head_sha?.slice(0, 7)}</span>
          </span>
        }
      />
      <ReviewWorkspace review={review} repoName={repo?.full_name ?? "repository"} repoHtmlUrl={repo?.html_url ?? null} />
    </div>
  );
}
