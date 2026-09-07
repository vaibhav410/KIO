import { ExternalLink, Lock } from "lucide-react";
import Link from "next/link";

import { RepoActions } from "@/components/repos/repo-actions";
import { Badge } from "@/components/ui/badge";
import type { Repository } from "@/lib/types";
import { formatRelative } from "@/lib/utils";

const statusTone: Record<string, "neutral" | "info" | "success" | "danger" | "warning"> = {
  none: "neutral",
  queued: "info",
  running: "info",
  done: "success",
  failed: "danger",
};

export function RepoList({ repos }: { repos: Repository[] }) {
  return (
    <ul className="divide-y divide-line overflow-hidden rounded-card border border-line bg-card">
      {/* Rows stack on a phone: the action group needs ~250px, which left the repository
          details squeezed underneath the buttons on a 375px screen. */}
      {repos.map((repo) => (
        <li key={repo.id} className="flex flex-col gap-3 px-4 py-4 sm:flex-row sm:items-center sm:gap-4 sm:px-5">
          <div className="min-w-0 flex-1">
            <div className="flex flex-wrap items-center gap-2">
              <Link href={`/repos/${repo.id}`} className="break-all font-mono text-[13px] font-medium text-ink hover:text-primary">
                {repo.full_name}
              </Link>
              <a href={repo.html_url} target="_blank" rel="noreferrer" aria-label="Open on GitHub" className="text-ink-muted hover:text-ink">
                <ExternalLink className="size-3" aria-hidden />
              </a>
              {repo.private ? (
                <Badge tone="neutral">
                  <Lock className="size-3" aria-hidden /> private
                </Badge>
              ) : null}
              {repo.language ? <Badge tone="info">{repo.language}</Badge> : null}
              <Badge tone={statusTone[repo.analysis_status] ?? "neutral"}>analysis: {repo.analysis_status}</Badge>
            </div>
            <p className="mt-1 text-sm text-ink-muted max-sm:line-clamp-2 sm:truncate">
              {repo.description ?? "No description"} · default branch{" "}
              <span className="font-mono">{repo.default_branch}</span> · analyzed {formatRelative(repo.last_synced_at)}
            </p>
          </div>
          <RepoActions repo={repo} />
        </li>
      ))}
    </ul>
  );
}
