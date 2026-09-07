import Link from "next/link";

import { PageHeader } from "@/components/layout/app-shell";
import { DocsPanel } from "@/components/docs/docs-panel";
import { EmptyState } from "@/components/ui/empty-state";
import { Notice } from "@/components/ui/notice";
import { ApiError } from "@/lib/api";
import { serverApi } from "@/lib/api-server";
import type { DocList, Me, Repository } from "@/lib/types";

export const metadata = { title: "Documentation" };
export const dynamic = "force-dynamic";

export default async function DocsPage() {
  let me: Me;
  let repos: Repository[] = [];
  let docs: DocList = { items: [] };
  try {
    me = await serverApi<Me>("/api/me");
    if (me.github) {
      [repos, docs] = await Promise.all([
        serverApi<Repository[]>("/api/repos"),
        serverApi<DocList>("/api/docs"),
      ]);
    }
  } catch (err) {
    return (
      <>
        <PageHeader title="Documentation" />
        <Notice tone="danger" title="Could not load documentation">
          {err instanceof ApiError ? err.message : "Unexpected error."}
        </Notice>
      </>
    );
  }

  return (
    <div className="space-y-6">
      <PageHeader
        title="Documentation"
        description="README and API reference generated from the repository analysis. Every module, route and command shown is one KIO actually found in the code."
      />
      {!me.github ? (
        <EmptyState
          title="Connect GitHub to generate documentation"
          description="Documentation is built from a repository analysis, which needs repository access."
          action={
            <Link href="/settings/integrations" className="text-sm font-medium text-primary hover:underline">
              Go to Integrations →
            </Link>
          }
        />
      ) : (
        <DocsPanel repos={repos} initialDocs={docs.items} />
      )}
    </div>
  );
}
