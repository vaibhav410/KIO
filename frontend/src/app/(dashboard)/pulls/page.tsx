import Link from "next/link";

import { PageHeader } from "@/components/layout/app-shell";
import { PullInboxView } from "@/components/pulls/pull-inbox";
import { EmptyState } from "@/components/ui/empty-state";
import { Notice } from "@/components/ui/notice";
import { ApiError } from "@/lib/api";
import { serverApi } from "@/lib/api-server";
import type { Me, PullInbox } from "@/lib/types";

export const metadata = { title: "Pull requests" };
export const dynamic = "force-dynamic";

export default async function PullsPage() {
  let me: Me;
  let inbox: PullInbox = { items: [], connected_repos: 0, github_search_error: null };
  try {
    me = await serverApi<Me>("/api/me");
    if (me.github) inbox = await serverApi<PullInbox>("/api/pulls?state=open&scope=all");
  } catch (err) {
    return (
      <>
        <PageHeader title="Pull requests" />
        <Notice tone="danger" title="Could not load pull requests">{err instanceof ApiError ? err.message : "Unexpected error."}</Notice>
      </>
    );
  }

  return (
    <div className="space-y-6">
      <PageHeader
        title="Pull requests"
        description="Every PR from your connected repositories, plus PRs involving you anywhere on GitHub. Connect, analyze, then review - KIO reads only; nothing is written until you approve."
      />
      {!me.github ? (
        <EmptyState
          title="Connect GitHub to see your pull requests"
          description="Login stays with Clerk. GitHub is connected separately, only for repository access."
          action={<Link href="/settings/integrations" className="text-sm font-medium text-primary hover:underline">Go to Integrations →</Link>}
        />
      ) : (
        <PullInboxView initial={inbox} />
      )}
    </div>
  );
}
