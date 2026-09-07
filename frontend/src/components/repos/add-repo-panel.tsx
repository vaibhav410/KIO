"use client";

import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { Check, Lock, Plus, Search, X } from "lucide-react";
import { useRouter } from "next/navigation";
import { useMemo, useState } from "react";

import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import { Notice } from "@/components/ui/notice";
import { ApiError } from "@/lib/api";
import type { AvailableRepo, AvailableReposPage } from "@/lib/types";
import { useApi } from "@/lib/use-api";

export function AddRepoPanel() {
  const [open, setOpen] = useState(false);
  return (
    <>
      <Button onClick={() => setOpen(true)}>
        <Plus className="size-4" aria-hidden /> Add repository
      </Button>
      {open ? <AvailableReposDialog onClose={() => setOpen(false)} /> : null}
    </>
  );
}

function AvailableReposDialog({ onClose }: { onClose: () => void }) {
  const { request } = useApi();
  const router = useRouter();
  const queryClient = useQueryClient();
  const [query, setQuery] = useState("");
  const [page, setPage] = useState(1);

  const available = useQuery({
    queryKey: ["available-repos", page],
    queryFn: () => request<AvailableReposPage>(`/api/repos/available?page=${page}&per_page=50`),
  });

  const connect = useMutation({
    mutationFn: (repo: AvailableRepo) =>
      request("/api/repos", { method: "POST", body: { github_repo_id: repo.github_repo_id } }),
    onSuccess: () => {
      void queryClient.invalidateQueries({ queryKey: ["available-repos"] });
      router.refresh();
    },
  });

  const items = useMemo(() => {
    const q = query.trim().toLowerCase();
    const list = available.data?.items ?? [];
    return q ? list.filter((r) => r.full_name.toLowerCase().includes(q)) : list;
  }, [available.data, query]);

  const error = available.error instanceof ApiError ? available.error : null;

  return (
    <div
      role="dialog"
      aria-modal
      aria-labelledby="add-repo-title"
      className="fixed inset-0 z-50 flex items-start justify-center bg-black/60 p-4 pt-[10vh]"
      onClick={onClose}
    >
      <div
        className="flex max-h-[75vh] w-full max-w-2xl flex-col overflow-hidden rounded-card border border-line bg-card shadow-overlay"
        onClick={(e) => e.stopPropagation()}
      >
        <div className="flex items-center gap-3 border-b border-line px-4 py-3">
          <Search className="size-4 text-ink-muted" aria-hidden />
          <input
            autoFocus
            value={query}
            onChange={(e) => setQuery(e.target.value)}
            placeholder="Filter repositories…"
            aria-label="Filter repositories"
            className="flex-1 bg-transparent text-sm outline-none placeholder:text-ink-muted"
          />
          <h2 id="add-repo-title" className="sr-only">
            Add repository
          </h2>
          <button onClick={onClose} className="rounded-control p-1 text-ink-muted hover:bg-surface hover:text-ink" aria-label="Close">
            <X className="size-4" />
          </button>
        </div>

        <div className="min-h-0 flex-1 overflow-y-auto">
          {available.isPending ? (
            <p className="px-4 py-8 text-center text-sm text-ink-muted">Loading your GitHub repositories…</p>
          ) : error ? (
            <div className="p-4">
              <Notice tone={error.status === 429 ? "warning" : "danger"} title={error.code.replaceAll("_", " ")}>
                {error.message}
              </Notice>
            </div>
          ) : items.length === 0 ? (
            <p className="px-4 py-8 text-center text-sm text-ink-muted">No repositories match.</p>
          ) : (
            <ul className="divide-y divide-line">
              {items.map((repo) => (
                <li key={repo.github_repo_id} className="flex items-center gap-3 px-4 py-3">
                  <div className="min-w-0 flex-1">
                    <div className="flex items-center gap-2">
                      <span className="truncate font-mono text-[13px] font-medium text-ink">{repo.full_name}</span>
                      {repo.private ? (
                        <Badge tone="neutral">
                          <Lock className="size-3" aria-hidden /> private
                        </Badge>
                      ) : null}
                      {repo.language ? <Badge tone="info">{repo.language}</Badge> : null}
                    </div>
                    {repo.description ? (
                      <p className="mt-0.5 truncate text-xs text-ink-muted">{repo.description}</p>
                    ) : null}
                  </div>
                  {repo.connected ? (
                    <Badge tone="success">
                      <Check className="size-3" aria-hidden /> connected
                    </Badge>
                  ) : (
                    <Button
                      size="sm"
                      variant="secondary"
                      loading={connect.isPending && connect.variables?.github_repo_id === repo.github_repo_id}
                      onClick={() => connect.mutate(repo)}
                    >
                      Connect
                    </Button>
                  )}
                </li>
              ))}
            </ul>
          )}
        </div>

        <div className="flex items-center justify-between border-t border-line px-4 py-2 text-xs text-ink-muted">
          <span>Page {page}</span>
          <div className="flex gap-2">
            <Button variant="ghost" size="sm" disabled={page === 1} onClick={() => setPage((p) => p - 1)}>
              Previous
            </Button>
            <Button
              variant="ghost"
              size="sm"
              disabled={!available.data?.has_more}
              onClick={() => setPage((p) => p + 1)}
            >
              Next
            </Button>
          </div>
        </div>
      </div>
    </div>
  );
}
