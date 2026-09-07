import { ExternalLink } from "lucide-react";
import Link from "next/link";

import { PageHeader } from "@/components/layout/app-shell";
import { AnalysisMap } from "@/components/repos/analysis-map";
import { ContextPanel } from "@/components/repos/context-panel";
import { AnalyzeButton } from "@/components/repos/repo-actions";
import { RepoReviewPanel } from "@/components/repos/repo-review-panel";
import { Badge } from "@/components/ui/badge";
import { Notice } from "@/components/ui/notice";
import { ApiError } from "@/lib/api";
import { serverApi } from "@/lib/api-server";
import type { AnalysisSummary, Repository } from "@/lib/types";
import { formatRelative } from "@/lib/utils";

export const dynamic = "force-dynamic";

export default async function RepoDetailPage({ params }: { params: Promise<{ id: string }> }) {
  const { id } = await params;
  let repo: Repository;
  let analysis: AnalysisSummary;
  try {
    [repo, analysis] = await Promise.all([serverApi<Repository>(`/api/repos/${id}`), serverApi<AnalysisSummary>(`/api/repos/${id}/analysis`)]);
  } catch (err) {
    const e = err instanceof ApiError ? err : null;
    return (
      <>
        <PageHeader title="Repository" />
        <Notice tone={e?.status === 404 ? "warning" : "danger"} title={e?.status === 404 ? "Repository not found" : "Could not load repository"}>
          <Link href="/repos" className="text-primary hover:underline">Back to repositories</Link>
        </Notice>
      </>
    );
  }

  const st = analysis.stats;
  const langs = st ? Object.entries(st.languages) : [];
  const done = analysis.status === "done" && st !== null;

  return (
    <div className="space-y-6">
      <PageHeader
        title={repo.full_name}
        description={
          <span className="flex flex-wrap items-center gap-2">
            <a href={repo.html_url} target="_blank" rel="noreferrer" className="inline-flex items-center gap-1 hover:text-ink">
              GitHub <ExternalLink className="size-3" aria-hidden />
            </a>
            · branch <span className="font-mono">{analysis.ref ?? repo.default_branch}</span>
            · analysis <Badge tone={done ? "success" : analysis.status === "failed" ? "danger" : "neutral"}>{analysis.status}</Badge>
            {analysis.last_synced_at ? <span>· {formatRelative(analysis.last_synced_at)}</span> : null}
          </span>
        }
        action={
          <span className="flex items-center gap-2">
            {done ? (
              <Link href={`/reviews?repo=${repo.id}`} className="inline-flex h-9 items-center gap-1.5 rounded-control border border-line bg-card px-4 text-sm font-medium text-ink hover:border-ink-muted/60">
                Review a PR
              </Link>
            ) : null}
            <AnalyzeButton repo={repo} size="md" />
          </span>
        }
      />

      {analysis.status === "failed" ? <Notice tone="danger" title="Analysis failed">{analysis.error}</Notice> : null}
      {analysis.caps?.truncated ? (
        <Notice tone="warning" title="Analysis capped">
          {analysis.caps.reason ?? "size cap reached"}{analysis.caps.degraded.length ? ` · degraded: ${analysis.caps.degraded.join(", ")}` : ""}. Reviews will label findings as needing verification where context is thin.
        </Notice>
      ) : null}

      {!done ? (
        <Notice tone="info" title="No analysis yet">
          Analysis downloads the default branch once (one API call), parses Python and JS/TS statically - never executing repository code - and stores the graph every review reads from.
        </Notice>
      ) : (
        <>
          <section className="grid gap-3 md:grid-cols-5">
            <Stat label="files" value={st.files} sub={`${st.parsed} parsed`} />
            <Stat label="symbols" value={st.defs} sub="functions · classes · types" />
            <Stat label="import edges" value={st.edges} sub="resolved in-repo" />
            <Stat label="routes" value={st.routes} sub="FastAPI · Flask · Express · Next" />
            <Stat label="parse errors" value={st.parse_errors} sub={st.parse_errors ? "files skipped" : "clean"} />
          </section>

          <section className="grid gap-4 md:grid-cols-[1.2fr_1fr]">
            <div className="rounded-card border border-line bg-card p-5">
              <p className="eyebrow mb-3 text-ink-muted">Languages · frameworks</p>
              <div className="flex h-2 overflow-hidden rounded-full bg-white/10">
                {langs.slice(0, 8).map(([name, share], i) => (
                  <span key={name} title={`${name} ${(share * 100).toFixed(1)}%`} style={{ width: `${share * 100}%`, background: palette(i) }} />
                ))}
              </div>
              <ul className="mt-2 flex flex-wrap gap-x-4 gap-y-1 font-mono text-[11px] text-ink-muted">
                {langs.slice(0, 8).map(([name, share], i) => (
                  <li key={name} className="inline-flex items-center gap-1.5"><span className="size-2 rounded-full" style={{ background: palette(i) }} /> {name} {(share * 100).toFixed(1)}%</li>
                ))}
              </ul>
              <div className="mt-4 flex flex-wrap gap-1.5">
                {st.frameworks.map((f) => <Badge key={f} tone="neutral">{f}</Badge>)}
              </div>
            </div>
            <div className="rounded-card border border-line bg-card p-5">
              <p className="eyebrow mb-3 text-ink-muted">Verification inputs</p>
              <dl className="space-y-2 text-sm">
                <div><dt className="text-ink-muted">test command</dt><dd className="font-mono text-ink">{analysis.test_command ?? "none detected"} <span className="text-[11px] text-ink-muted">({analysis.test_command_source})</span></dd></div>
                <div><dt className="text-ink-muted">key files</dt><dd className="font-mono text-[12px] text-ink">{analysis.key_files.join(" · ") || "-"}</dd></div>
                <div><dt className="text-ink-muted">file roles</dt><dd className="flex flex-wrap gap-1.5">{Object.entries(analysis.roles).map(([r, n]) => <Badge key={r} tone="neutral">{r} · {n}</Badge>)}</dd></div>
              </dl>
            </div>
          </section>

          {analysis.mind_map ? (
            <section className="rounded-card border border-line bg-card p-5">
              <p className="eyebrow mb-3 text-ink-muted">Repository map</p>
              <AnalysisMap data={analysis.mind_map} name={repo.name} />
            </section>
          ) : null}

          {analysis.routes.length ? (
            <section className="rounded-card border border-line bg-card">
              <p className="eyebrow border-b border-line px-5 py-3 text-ink-muted">Routes · {analysis.routes.length}</p>
              <ul className="max-h-72 divide-y divide-line overflow-auto">
                {analysis.routes.slice(0, 60).map((r, i) => (
                  <li key={`${r.handler}-${i}`} className="grid grid-cols-[56px_minmax(0,1fr)] gap-x-3 px-5 py-1.5 font-mono text-[12px] sm:grid-cols-[70px_minmax(0,1fr)_minmax(0,1fr)]">
                    <span className="text-primary">{r.method}</span>
                    <span className="truncate text-ink">{r.path}</span>
                    <span className="col-span-2 truncate text-ink-muted sm:col-span-1">{r.handler}</span>
                  </li>
                ))}
              </ul>
            </section>
          ) : null}
        </>
      )}

      <RepoReviewPanel repoId={repo.id} analyzed={done} />
      <ContextPanel repoId={repo.id} analyzed={done} />
    </div>
  );
}

function Stat({ label, value, sub }: { label: string; value: number; sub: string }) {
  return (
    <div className="rounded-card border border-line bg-card p-4">
      <p className="font-mono text-[10px] uppercase tracking-wider text-ink-muted">{label}</p>
      <p className="mt-1 text-[22px] font-semibold text-ink">{value.toLocaleString()}</p>
      <p className="text-[11px] text-ink-muted">{sub}</p>
    </div>
  );
}

function palette(i: number): string {
  const p = ["#1fc7a0", "#5ec8ff", "#9b8cff", "#ffc53d", "#ff8a5c", "#e54666", "#b5b2b9", "#4fd1a5"];
  return p[i % p.length] ?? "#4fd1a5";
}
