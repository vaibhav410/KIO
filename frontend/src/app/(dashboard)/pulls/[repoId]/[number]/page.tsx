import Link from "next/link";

import { PageHeader } from "@/components/layout/app-shell";
import { PrDetail } from "@/components/pulls/pr-detail";
import { Notice } from "@/components/ui/notice";
import { ApiError } from "@/lib/api";
import { serverApi } from "@/lib/api-server";
import type { PullDetail } from "@/lib/types";

export const dynamic = "force-dynamic";

export default async function PullPage({ params }: { params: Promise<{ repoId: string; number: string }> }) {
  const { repoId, number } = await params;
  let pr: PullDetail;
  try {
    pr = await serverApi<PullDetail>(`/api/pulls/${repoId}/${Number(number)}`);
  } catch (err) {
    const e = err instanceof ApiError ? err : null;
    return (
      <>
        <PageHeader title="Pull request" />
        <Notice tone={e?.status === 404 ? "warning" : "danger"} title={e?.status === 404 ? "Pull request not found" : "Could not load pull request"}>
          {e?.message} <Link href="/pulls" className="text-primary hover:underline">Back to pull requests</Link>
        </Notice>
      </>
    );
  }

  return (
    <div className="space-y-4">
      <PageHeader
        title={`#${pr.number} ${pr.title}`}
        description={
          <span className="flex flex-wrap items-center gap-2">
            <Link href={`/repos/${pr.repo_id}`} className="font-mono hover:text-ink">{pr.repo_full_name}</Link>
            <span>·</span>
            <Link href="/pulls" className="hover:text-ink">all pull requests</Link>
          </span>
        }
      />
      <PrDetail pr={pr} />
    </div>
  );
}
