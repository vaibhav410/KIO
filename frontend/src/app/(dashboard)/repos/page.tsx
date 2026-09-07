import { FolderGit2, Github } from "lucide-react";
import Link from "next/link";

import { PageHeader } from "@/components/layout/app-shell";
import { AddRepoPanel } from "@/components/repos/add-repo-panel";
import { RepoList } from "@/components/repos/repo-list";
import { EmptyState } from "@/components/ui/empty-state";
import { Notice } from "@/components/ui/notice";
import { ApiError } from "@/lib/api";
import { serverApi } from "@/lib/api-server";
import type { Me, Repository } from "@/lib/types";

export const metadata = { title: "Repositories" };
export const dynamic = "force-dynamic";

export default async function ReposPage() {
  let me: Me;
  let repos: Repository[] = [];
  try {
    me = await serverApi<Me>("/api/me");
    if (me.github) repos = await serverApi<Repository[]>("/api/repos");
  } catch (err) {
    const apiErr = err instanceof ApiError ? err : null;
    return (
      <>
        <PageHeader title="Repositories" />
        <Notice tone={apiErr?.isUnavailable ? "warning" : "danger"} title="Could not load repositories">
          {apiErr?.isUnavailable
            ? "The backend is recovering a dependency. This resolves itself - refresh in a moment."
            : (apiErr?.message ?? "Unexpected error.")}
        </Notice>
      </>
    );
  }

  if (!me.github) {
    return (
      <>
        <PageHeader title="Repositories" description="Connect GitHub to bring repositories into KIO." />
        <EmptyState
          icon={<Github className="size-5" aria-hidden />}
          title="GitHub is not connected yet"
          description="KIO analyzes and reviews repositories you explicitly connect. Your GitHub token is encrypted at rest and never leaves the backend."
          action={
            <Link
              href="/settings/integrations"
              className="inline-flex h-9 items-center gap-2 rounded-control bg-primary px-4 text-sm font-semibold text-ink-inverse hover:bg-primary-strong"
            >
              <Github className="size-4" aria-hidden /> Connect GitHub
            </Link>
          }
        />
      </>
    );
  }

  return (
    <>
      <PageHeader
        title="Repositories"
        description={`Connected as @${me.github.login}.`}
        action={<AddRepoPanel />}
      />
      {repos.length === 0 ? (
        <EmptyState
          icon={<FolderGit2 className="size-5" aria-hidden />}
          title="No repositories connected"
          description="Pick the repositories KIO should know about. You can add or remove them at any time."
          action={<AddRepoPanel />}
        />
      ) : (
        <RepoList repos={repos} />
      )}
    </>
  );
}
