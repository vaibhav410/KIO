"use client";

import { useQuery } from "@tanstack/react-query";
import { FileSearch, GitCommitHorizontal, Sparkles } from "lucide-react";
import { useMemo, useState } from "react";

import { RunReviewButton } from "@/components/pulls/run-review-button";
import { Notice } from "@/components/ui/notice";
import { ApiError } from "@/lib/api";
import type { Hotspots } from "@/lib/types";
import { useApi } from "@/lib/use-api";

type Mode = "auto" | "changes" | "files";

const modes: { id: Mode; label: string; icon: typeof Sparkles; blurb: string }[] = [
  { id: "auto", label: "Auto hotspots", icon: Sparkles, blurb: "Route handlers, data models and the most depended-on modules, picked from the repository graph." },
  { id: "changes", label: "Recent changes", icon: GitCommitHorizontal, blurb: "Everything touched by the last N commits on the default branch, as one diff." },
  { id: "files", label: "Pick files", icon: FileSearch, blurb: "Choose exactly which files to read." },
];

/** Review a repository with no pull request: same reviewer, same evidence rules, same approval gate. */
export function RepoReviewPanel({ repoId, analyzed }: { repoId: string; analyzed: boolean }) {
  const { request } = useApi();
  const [mode, setMode] = useState<Mode>("auto");
  const [commits, setCommits] = useState(20);
  const [picked, setPicked] = useState<string[]>([]);
  const [extra, setExtra] = useState("");
  const [error, setError] = useState<string | null>(null);

  const hotspots = useQuery({
    queryKey: ["hotspots", repoId],
    queryFn: () => request<Hotspots>(`/api/repos/${repoId}/hotspots`),
    enabled: analyzed,
    staleTime: 5 * 60_000,
  });
  const max = hotspots.data?.max_files ?? 12;

  const paths = useMemo(() => {
    const typed = extra.split(/[\n,]/).map((s) => s.trim()).filter(Boolean);
    return Array.from(new Set([...picked, ...typed])).slice(0, max);
  }, [picked, extra, max]);

  const body: Record<string, unknown> = mode === "changes" ? { mode, commits } : mode === "files" ? { mode, paths } : { mode };
  const canRun = analyzed && (mode !== "files" || paths.length > 0);

  return (
    <section className="rounded-card border border-line bg-card">
      <div className="flex flex-wrap items-center justify-between gap-3 border-b border-line px-5 py-4">
        <div>
          <h2 className="text-[15px] font-semibold text-ink">Review the repository</h2>
          <p className="text-[13px] text-ink-muted">No pull request needed. Files are read in budgeted chunks; findings need evidence; you approve before anything leaves KIO.</p>
        </div>
        <RunReviewButton repoId={repoId} endpoint={`/api/repos/${repoId}/review`} body={body} label="Review repository" size="md" disabled={!canRun} onError={setError} />
      </div>

      <div className="space-y-4 px-5 py-4">
        {!analyzed ? <Notice tone="info">Run analysis first so KIO knows the routes, models, imports and tests it should read.</Notice> : null}
        {error ? <Notice tone="danger" title="Review failed">{error}</Notice> : null}

        <div className="grid gap-2 sm:grid-cols-3" role="radiogroup" aria-label="Review scope">
          {modes.map((m) => (
            <button
              key={m.id}
              type="button"
              role="radio"
              aria-checked={mode === m.id}
              onClick={() => setMode(m.id)}
              className={`rounded-control border p-3 text-left transition-colors ${mode === m.id ? "border-primary bg-primary-soft" : "border-line bg-surface hover:border-ink-muted/60"}`}
            >
              <span className="flex items-center gap-2 text-[13px] font-medium text-ink">
                <m.icon className="size-4 text-primary" aria-hidden /> {m.label}
              </span>
              <span className="mt-1 block text-[12px] leading-5 text-ink-muted">{m.blurb}</span>
            </button>
          ))}
        </div>

        {mode === "changes" ? (
          <label className="flex items-center gap-3 text-sm text-ink">
            Commits to include
            <input
              type="number"
              min={1}
              max={50}
              value={commits}
              onChange={(e) => setCommits(Math.min(50, Math.max(1, Number(e.target.value) || 1)))}
              className="h-8 w-20 rounded-control border border-line bg-surface px-2 font-mono text-[13px] text-ink"
            />
            <span className="text-[12px] text-ink-muted">on the default branch, newest first</span>
          </label>
        ) : null}

        {mode !== "changes" ? (
          <div>
            <p className="eyebrow mb-2 text-ink-muted">
              {mode === "auto" ? `What Auto will read (up to ${max} files)` : `Pick up to ${max} files · ${paths.length} selected`}
            </p>
            {hotspots.isPending && analyzed ? (
              <p className="text-[12px] text-ink-muted">Ranking files from the repository graph…</p>
            ) : hotspots.error ? (
              <Notice tone="warning">{hotspots.error instanceof ApiError ? hotspots.error.message : "Could not rank files."}</Notice>
            ) : (
              <ul className="divide-y divide-line rounded-control border border-line">
                {(hotspots.data?.items ?? []).map((h) => (
                  <li key={h.path} className="flex items-center gap-3 px-3 py-2">
                    {mode === "files" ? (
                      <input
                        type="checkbox"
                        aria-label={`select ${h.path}`}
                        checked={picked.includes(h.path)}
                        onChange={(e) => setPicked((p) => (e.target.checked ? [...p, h.path] : p.filter((x) => x !== h.path)))}
                        className="accent-primary"
                      />
                    ) : null}
                    <span className="min-w-0 flex-1 truncate font-mono text-[12px] text-ink">{h.path}</span>
                    <span className="hidden truncate text-[11px] text-ink-muted sm:block">{h.reason}</span>
                    <span className="font-mono text-[11px] text-ink-muted">{(h.size / 1024).toFixed(1)} KB</span>
                  </li>
                ))}
              </ul>
            )}
            {mode === "files" ? (
              <textarea
                value={extra}
                onChange={(e) => setExtra(e.target.value)}
                rows={2}
                placeholder="More paths, one per line (e.g. app/services/billing.py)"
                className="mt-2 w-full rounded-control border border-line bg-surface px-3 py-2 font-mono text-[12px] text-ink placeholder:text-ink-muted"
              />
            ) : null}
          </div>
        ) : null}
      </div>
    </section>
  );
}
