"use client";

import { useMutation } from "@tanstack/react-query";
import { Download, ExternalLink, GitFork, Loader2, RefreshCw, Search, Star, X } from "lucide-react";
import { useRouter } from "next/navigation";
import { useCallback, useEffect, useMemo, useRef, useState } from "react";

import { GuidancePanel } from "@/components/explore/contribution-guidance";
import { MindMapView, ROLE_COLORS, type MindMapHandle } from "@/components/explore/mind-map";
import { Button } from "@/components/ui/shadcn-button";
import { API_URL, ApiError, apiRequest } from "@/lib/api";
import type { Difficulty, MindMapNode, Opportunity, PublicAnalysis } from "@/lib/types";

const DIFFICULTY_STYLE: Record<Difficulty, string> = {
  beginner: "text-primary border-primary/30 bg-primary/10",
  intermediate: "text-amber border-amber/30 bg-amber/10",
  advanced: "text-sev-high border-sev-high/30 bg-sev-high/10",
};

export function Explorer({ initialRepo }: { initialRepo?: string }) {
  const router = useRouter();
  const [url, setUrl] = useState(initialRepo ?? "");
  const [analysis, setAnalysis] = useState<PublicAnalysis | null>(null);
  const [selected, setSelected] = useState<MindMapNode | null>(null);
  const [difficulty, setDifficulty] = useState<Difficulty | "all">("all");
  const [skills, setSkills] = useState<string[]>([]);
  const [guidanceFor, setGuidanceFor] = useState<Opportunity | null>(null);
  const mapRef = useRef<MindMapHandle>(null);

  const analyze = useMutation({
    mutationFn: (vars: { repo_url: string; force?: boolean }) =>
      apiRequest<PublicAnalysis>("/api/public/analyze", { method: "POST", body: vars }),
    // A sleeping free-tier backend can take up to a minute to wake, longer than one request's
    // 30s timeout. Retry only when the backend was unreachable - never on a real API error.
    retry: (failures, err) => err instanceof ApiError && err.code === "network_error" && failures < 2,
    retryDelay: 3_000,
    onSuccess: (data, vars) => {
      setAnalysis(data);
      setSelected(null);
      if (!vars.force) router.replace(`/explore?repo=${encodeURIComponent(`${data.owner}/${data.name}`)}`);
    },
  });

  useEffect(() => {
    if (initialRepo && !analysis && !analyze.isPending) analyze.mutate({ repo_url: initialRepo });
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [initialRepo]);

  const onSelect = useCallback((node: MindMapNode | null) => setSelected(node), []);

  const error = analyze.error instanceof ApiError ? analyze.error : null;

  /**
   * Skill matching (FR-F5), mirroring the backend rule so the list and the API agree: an
   * issue survives only if it shares a tag with the selected skills, and issues are ranked
   * by how many overlap. Selecting nothing is the plain listing, easiest first.
   */
  const opportunities = useMemo(() => {
    if (!analysis) return [];
    const order: Record<Difficulty, number> = { beginner: 0, intermediate: 1, advanced: 2 };
    return analysis.opportunities
      .filter((o) => difficulty === "all" || o.difficulty === difficulty)
      .map((o) => ({ ...o, matched: skills.filter((s) => o.skills_tags.includes(s)) }))
      .filter((o) => skills.length === 0 || o.matched.length > 0)
      .sort(
        (a, b) =>
          b.matched.length - a.matched.length ||
          order[a.difficulty] - order[b.difficulty] ||
          b.comments - a.comments ||
          a.number - b.number,
      );
  }, [analysis, difficulty, skills]);

  const toggleSkill = (tag: string) =>
    setSkills((current) => (current.includes(tag) ? current.filter((s) => s !== tag) : [...current, tag]));

  const allSkills = useMemo(() => {
    const counts = new Map<string, number>();
    analysis?.opportunities.forEach((o) => o.skills_tags.forEach((t) => counts.set(t, (counts.get(t) ?? 0) + 1)));
    return [...counts.entries()].sort((a, b) => b[1] - a[1]).slice(0, 12);
  }, [analysis]);

  const downloadBlob = (blob: Blob, filename: string) => {
    const href = URL.createObjectURL(blob);
    const a = document.createElement("a");
    a.href = href;
    a.download = filename;
    a.click();
    setTimeout(() => URL.revokeObjectURL(href), 1000);
  };

  const downloadSvg = () => {
    const s = mapRef.current?.serialize();
    if (!s || !analysis) return;
    downloadBlob(new Blob([s.svg], { type: "image/svg+xml" }), `kio-${analysis.owner}-${analysis.name}-mindmap.svg`);
  };

  const downloadPng = () => {
    const s = mapRef.current?.serialize();
    if (!s || !analysis) return;
    const img = new Image();
    const scale = 2;
    img.onload = () => {
      const canvas = document.createElement("canvas");
      canvas.width = s.width * scale;
      canvas.height = s.height * scale;
      const ctx = canvas.getContext("2d");
      if (!ctx) return;
      ctx.fillStyle = "#0b0e19";
      ctx.fillRect(0, 0, canvas.width, canvas.height);
      ctx.drawImage(img, 0, 0, canvas.width, canvas.height);
      canvas.toBlob((blob) => blob && downloadBlob(blob, `kio-${analysis.owner}-${analysis.name}-mindmap.png`), "image/png");
    };
    img.src = `data:image/svg+xml;charset=utf-8,${encodeURIComponent(s.svg)}`;
  };

  const st = analysis?.structure;

  return (
    <div className="space-y-8">
      <form
        className="flex flex-col gap-3 sm:flex-row"
        onSubmit={(e) => {
          e.preventDefault();
          if (url.trim()) analyze.mutate({ repo_url: url.trim() });
        }}
      >
        <label className="relative flex-1">
          <Search className="pointer-events-none absolute left-3 top-1/2 size-4 -translate-y-1/2 text-muted-foreground" aria-hidden />
          <input
            value={url}
            onChange={(e) => setUrl(e.target.value)}
            placeholder="https://github.com/owner/repository  or  owner/repository"
            aria-label="Public GitHub repository URL"
            className="h-11 w-full rounded-lg border border-border bg-card pl-10 pr-3 font-mono text-sm text-foreground outline-none placeholder:text-muted-foreground focus:border-primary"
          />
        </label>
        <Button type="submit" size="lg" className="h-11" disabled={analyze.isPending || !url.trim()}>
          {analyze.isPending ? <Loader2 className="size-4 animate-spin" aria-hidden /> : null}
          {analyze.isPending ? "Analyzing…" : "Explore"}
        </Button>
      </form>

      {error ? (
        <div role="alert" className="rounded-lg border border-sev-high/30 bg-sev-high/10 px-4 py-3 text-sm">
          <p className="font-medium text-foreground">{error.message}</p>
          {error.status === 429 ? <p className="mt-1 text-muted-foreground">Cached repositories still open instantly.</p> : null}
        </div>
      ) : null}

      {!analysis && !analyze.isPending ? (
        <div className="rounded-xl border border-dashed border-border bg-card/40 px-6 py-14 text-center">
          <p className="font-mono text-xs tracking-widest text-primary">{"// PUBLIC REPOSITORIES ONLY · NO ACCOUNT NEEDED"}</p>
          <h2 className="mt-4 text-2xl">Paste any public GitHub repository.</h2>
          <p className="mx-auto mt-2 max-w-md text-sm text-muted-foreground">
            You get the structure, tech stack, an interactive mind map you can download, and open issues tagged by
            difficulty - cached for 24 hours.
          </p>
          <div className="mt-5 flex flex-wrap justify-center gap-2">
            {["vercel/next.js", "fastapi/fastapi", "pallets/flask", "expressjs/express"].map((r) => (
              <button
                key={r}
                type="button"
                onClick={() => {
                  setUrl(r);
                  analyze.mutate({ repo_url: r });
                }}
                className="rounded-md border border-border bg-card px-3 py-1.5 font-mono text-xs text-muted-foreground hover:border-primary/50 hover:text-foreground"
              >
                {r}
              </button>
            ))}
          </div>
        </div>
      ) : null}

      {analysis && st ? (
        <>
          {/* Repo header */}
          <section className="rounded-xl border border-border bg-card p-6">
            <div className="flex flex-wrap items-start justify-between gap-4">
              <div className="min-w-0">
                <div className="flex flex-wrap items-center gap-2">
                  <a href={st.repo.html_url ?? analysis.repo_url} target="_blank" rel="noreferrer" className="inline-flex items-center gap-1.5 font-mono text-lg text-foreground hover:text-primary">
                    {analysis.owner}/{analysis.name} <ExternalLink className="size-3.5 text-muted-foreground" aria-hidden />
                  </a>
                  {st.repo.license ? <span className="rounded-md border border-border px-1.5 py-0.5 font-mono text-[10px] text-muted-foreground">{st.repo.license}</span> : null}
                  <span className="rounded-md border border-border px-1.5 py-0.5 font-mono text-[10px] text-muted-foreground">
                    {analysis.cached ? "cached" : "fresh"} · {new Date(analysis.cached_at).toLocaleString()}
                  </span>
                </div>
                {st.repo.description ? <p className="mt-1 max-w-2xl text-sm text-muted-foreground">{st.repo.description}</p> : null}
                <div className="mt-3 flex flex-wrap gap-4 font-mono text-xs text-muted-foreground">
                  <span className="inline-flex items-center gap-1"><Star className="size-3.5" aria-hidden /> {st.repo.stars.toLocaleString()}</span>
                  <span className="inline-flex items-center gap-1"><GitFork className="size-3.5" aria-hidden /> {st.repo.forks.toLocaleString()}</span>
                  <span>{st.repo.open_issues.toLocaleString()} open issues</span>
                  <span>{st.stats.files.toLocaleString()} files · {st.stats.dirs.toLocaleString()} dirs · depth {st.stats.max_depth}</span>
                  {st.stats.truncated ? <span className="text-amber">tree capped at {st.stats.files.toLocaleString()} files</span> : null}
                </div>
              </div>
              <div className="flex gap-2">
                <Button variant="outline" size="sm" onClick={() => analyze.mutate({ repo_url: analysis.repo_url, force: true })} disabled={analyze.isPending}>
                  <RefreshCw className="size-3.5" aria-hidden /> Re-analyze
                </Button>
                <Button variant="outline" size="sm" asChild>
                  <a href={`${API_URL}/api/public/export?repo=${encodeURIComponent(`${analysis.owner}/${analysis.name}`)}`} download>
                    <Download className="size-3.5" aria-hidden /> JSON
                  </a>
                </Button>
              </div>
            </div>

            <div className="mt-5 grid gap-6 md:grid-cols-[1.2fr_1fr]">
              <div>
                <p className="mb-2 font-mono text-[11px] uppercase tracking-widest text-muted-foreground">Languages</p>
                <div className="flex h-2 overflow-hidden rounded-full bg-secondary">
                  {st.languages.slice(0, 8).map((l, i) => (
                    <span key={l.name} title={`${l.name} ${l.percent}%`} style={{ width: `${l.percent}%`, background: langColor(i) }} />
                  ))}
                </div>
                <ul className="mt-2 flex flex-wrap gap-x-4 gap-y-1 font-mono text-xs text-muted-foreground">
                  {st.languages.slice(0, 8).map((l, i) => (
                    <li key={l.name} className="inline-flex items-center gap-1.5">
                      <span className="size-2 rounded-full" style={{ background: langColor(i) }} /> {l.name} {l.percent}%
                    </li>
                  ))}
                </ul>
              </div>
              <div>
                <p className="mb-2 font-mono text-[11px] uppercase tracking-widest text-muted-foreground">Detected stack</p>
                <div className="flex flex-wrap gap-1.5">
                  {st.frameworks.length ? st.frameworks.map((f) => (
                    <span key={f} className="rounded-md border border-border bg-background px-2 py-0.5 text-xs text-foreground">{f}</span>
                  )) : <span className="text-xs text-muted-foreground">no recognisable manifests at the root</span>}
                </div>
              </div>
            </div>
          </section>

          {/* Mind map */}
          <section>
            <div className="mb-3 flex flex-wrap items-center justify-between gap-3">
              <div>
                <p className="font-mono text-[11px] uppercase tracking-widest text-primary">Mind map</p>
                <p className="text-sm text-muted-foreground">
                  {analysis.mind_map.nodes.length} nodes · zoom, pan, drag · click a node for details
                  {analysis.mind_map.meta.truncated ? " · largest directories shown" : ""}
                </p>
              </div>
              <div className="flex gap-2">
                <Button variant="outline" size="sm" onClick={() => mapRef.current?.resetView()}>Reset view</Button>
                <Button variant="outline" size="sm" onClick={downloadSvg}><Download className="size-3.5" aria-hidden /> SVG</Button>
                <Button size="sm" onClick={downloadPng}><Download className="size-3.5" aria-hidden /> PNG</Button>
              </div>
            </div>
            <div className="relative">
              <MindMapView ref={mapRef} data={analysis.mind_map} onSelect={onSelect} />
              {selected ? (
                <aside className="absolute right-3 top-3 w-72 rounded-lg border border-border bg-card/95 p-4 shadow-xl backdrop-blur">
                  <div className="flex items-start justify-between gap-2">
                    <p className="font-mono text-sm text-foreground">{selected.path || selected.label}</p>
                    <button onClick={() => setSelected(null)} aria-label="Close" className="text-muted-foreground hover:text-foreground"><X className="size-4" /></button>
                  </div>
                  <dl className="mt-3 space-y-1 font-mono text-xs text-muted-foreground">
                    <div className="flex justify-between"><dt>type</dt><dd className="text-foreground">{selected.type}</dd></div>
                    <div className="flex justify-between"><dt>role</dt><dd className="text-foreground">{selected.role}</dd></div>
                    <div className="flex justify-between"><dt>files</dt><dd className="text-foreground">{selected.files}</dd></div>
                    {selected.language ? <div className="flex justify-between"><dt>language</dt><dd className="text-foreground">{selected.language}</dd></div> : null}
                  </dl>
                  {st.repo.html_url && selected.path ? (
                    <a href={`${st.repo.html_url}/tree/${st.repo.default_branch}/${selected.path}`} target="_blank" rel="noreferrer" className="mt-3 inline-flex items-center gap-1 text-xs text-primary hover:underline">
                      Open on GitHub <ExternalLink className="size-3" aria-hidden />
                    </a>
                  ) : null}
                </aside>
              ) : null}
            </div>
            <ul className="mt-3 flex flex-wrap gap-x-4 gap-y-1 font-mono text-[11px] text-muted-foreground">
              {Object.entries(ROLE_COLORS).filter(([k]) => k !== "root").map(([role, color]) => (
                <li key={role} className="inline-flex items-center gap-1.5"><span className="size-2 rounded-full" style={{ background: color }} /> {role}</li>
              ))}
            </ul>
          </section>

          {/* Opportunities */}
          <section>
            <div className="mb-3 flex flex-wrap items-end justify-between gap-3">
              <div>
                <p className="font-mono text-[11px] uppercase tracking-widest text-primary">Contribution opportunities</p>
                <p className="text-sm text-muted-foreground">
                  {analysis.opportunity_summary.total} open issues · {analysis.opportunity_summary.beginner} beginner ·{" "}
                  {analysis.opportunity_summary.intermediate} intermediate · {analysis.opportunity_summary.advanced} advanced
                </p>
              </div>
              <div className="flex flex-wrap gap-1.5">
                {(["all", "beginner", "intermediate", "advanced"] as const).map((d) => (
                  <button
                    key={d}
                    type="button"
                    onClick={() => setDifficulty(d)}
                    className={`rounded-md border px-2.5 py-1 font-mono text-xs ${difficulty === d ? "border-primary text-foreground" : "border-border text-muted-foreground hover:text-foreground"}`}
                  >
                    {d}
                  </button>
                ))}
              </div>
            </div>
            {allSkills.length ? (
              <div className="mb-3">
                <p className="mb-1.5 font-mono text-[11px] text-muted-foreground">
                  {skills.length
                    ? `Matching ${skills.length} skill${skills.length > 1 ? "s" : ""} — most relevant first`
                    : "Pick your skills to rank these issues"}
                </p>
                <div className="flex flex-wrap gap-1.5">
                  {allSkills.map(([tag, n]) => {
                    const on = skills.includes(tag);
                    return (
                      <button
                        key={tag}
                        type="button"
                        aria-pressed={on}
                        onClick={() => toggleSkill(tag)}
                        className={`rounded-full border px-2.5 py-0.5 font-mono text-[11px] ${on ? "border-primary bg-primary/10 text-foreground" : "border-border text-muted-foreground hover:text-foreground"}`}
                      >
                        {on ? "✓ " : ""}
                        {tag} · {n}
                      </button>
                    );
                  })}
                  {skills.length ? (
                    <button
                      type="button"
                      onClick={() => setSkills([])}
                      className="rounded-full border border-border px-2.5 py-0.5 font-mono text-[11px] text-muted-foreground hover:text-foreground"
                    >
                      clear
                    </button>
                  ) : null}
                </div>
              </div>
            ) : null}
            {opportunities.length === 0 ? (
              <p className="rounded-lg border border-dashed border-border px-4 py-8 text-center text-sm text-muted-foreground">
                {analysis.opportunity_summary.total === 0
                  ? "This repository has no open issues right now."
                  : skills.length
                    ? `No open issue matches ${skills.join(", ")}. Try another skill.`
                    : "No issues match these filters."}
              </p>
            ) : (
              <ul className="divide-y divide-border overflow-hidden rounded-xl border border-border bg-card">
                {opportunities.map((o) => (
                  <li key={o.number} className="flex flex-wrap items-start gap-x-3 gap-y-2 px-4 py-3">
                    <span className={`mt-0.5 rounded-md border px-2 py-0.5 font-mono text-[11px] ${DIFFICULTY_STYLE[o.difficulty]}`}>{o.difficulty}</span>
                    <div className="min-w-[12rem] flex-1">
                      <a href={o.issue_url} target="_blank" rel="noreferrer" className="text-sm font-medium text-foreground hover:text-primary">
                        #{o.number} {o.title}
                      </a>
                      <p className="mt-0.5 text-xs text-muted-foreground">{o.reason}</p>
                      <div className="mt-1.5 flex flex-wrap items-center gap-1">
                        {o.skills_tags.map((t) => (
                          <span
                            key={t}
                            className={`rounded-full border px-2 py-px font-mono text-[10px] ${o.matched.includes(t) ? "border-primary/40 bg-primary/10 text-foreground" : "border-border text-muted-foreground"}`}
                          >
                            {t}
                          </span>
                        ))}
                        {o.matched.length ? (
                          <span className="font-mono text-[10px] text-primary">
                            {o.matched.length} skill match{o.matched.length > 1 ? "es" : ""}
                          </span>
                        ) : null}
                      </div>
                    </div>
                    <div className="flex shrink-0 items-center gap-3">
                      <span className="font-mono text-[11px] text-muted-foreground">{o.comments} comments</span>
                      <Button variant="outline" size="sm" onClick={() => setGuidanceFor(o)}>
                        How to contribute
                      </Button>
                    </div>
                  </li>
                ))}
              </ul>
            )}
            <p className="mt-3 font-mono text-[11px] text-muted-foreground">
              Difficulty is rule-based (labels, title, scope) - transparent and deterministic. Guidance is built from this
              repository&rsquo;s own structure, so it names real directories.
            </p>
          </section>
        </>
      ) : null}

      {guidanceFor && analysis ? (
        <GuidancePanel
          repo={`${analysis.owner}/${analysis.name}`}
          issue={guidanceFor}
          onClose={() => setGuidanceFor(null)}
        />
      ) : null}
    </div>
  );
}

function langColor(i: number): string {
  const palette = ["#1fc7a0", "#5ec8ff", "#9b8cff", "#ffc53d", "#ff8a5c", "#e54666", "#b5b2b9", "#4fd1a5"];
  return palette[i % palette.length] ?? "#4fd1a5";
}
