"use client";

import { useQuery } from "@tanstack/react-query";
import { AlertTriangle, Check, Code2, ExternalLink, FileDiff, RefreshCw, X } from "lucide-react";
import { useEffect, useMemo, useState } from "react";

import { highlightLine } from "@/components/landing/highlight";
import { FixPanel } from "@/components/reviews/fix-panel";
import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import { Notice } from "@/components/ui/notice";
import { ApiError } from "@/lib/api";
import type { Finding, ReviewFile, ReviewFiles, Severity } from "@/lib/types";
import { useApi } from "@/lib/use-api";

type Mode = "diff" | "file";

/* ---- severity presentation (Design §6 tokens; CRITICAL/INFO added for the inline review) ---- */
export const SEV_ORDER: Record<string, number> = { CRITICAL: 0, HIGH: 1, MEDIUM: 2, LOW: 3, INFO: 4 };
export const sevRow: Record<string, string> = {
  CRITICAL: "bg-sev-critical/25",
  HIGH: "bg-sev-high/15",
  MEDIUM: "bg-sev-medium/15",
  LOW: "bg-sev-low/12",
  INFO: "bg-sev-info/10",
};
export const sevDot: Record<string, string> = {
  CRITICAL: "bg-sev-critical",
  HIGH: "bg-sev-high",
  MEDIUM: "bg-sev-medium",
  LOW: "bg-sev-low",
  INFO: "bg-sev-info",
};
export const sevText: Record<string, string> = {
  CRITICAL: "text-sev-critical",
  HIGH: "text-sev-high",
  MEDIUM: "text-sev-medium",
  LOW: "text-sev-low",
  INFO: "text-sev-info",
};
export const sevBorder: Record<string, string> = {
  CRITICAL: "border-sev-critical",
  HIGH: "border-sev-high",
  MEDIUM: "border-sev-medium",
  LOW: "border-sev-low",
  INFO: "border-sev-info",
};
export const sevTone: Record<string, "danger" | "warning" | "info" | "neutral"> = {
  CRITICAL: "danger",
  HIGH: "danger",
  MEDIUM: "warning",
  LOW: "info",
  INFO: "neutral",
};
const statusTone: Record<string, "success" | "danger" | "warning" | "neutral"> = { added: "success", removed: "danger", modified: "warning", renamed: "neutral", reviewed: "neutral" };

export function worst(findings: Finding[]): Severity | null {
  let best: Severity | null = null;
  for (const f of findings) if (best === null || (SEV_ORDER[f.severity] ?? 9) < (SEV_ORDER[best] ?? 9)) best = f.severity;
  return best;
}

/** Unified-diff lines annotated with the new-file line number, so findings can be anchored. */
function parsePatch(patch: string): { kind: "hunk" | "add" | "del" | "ctx"; text: string; newLine: number | null }[] {
  const out: { kind: "hunk" | "add" | "del" | "ctx"; text: string; newLine: number | null }[] = [];
  let newLine = 0;
  for (const raw of patch.split("\n")) {
    if (raw.startsWith("@@")) {
      const m = /\+(\d+)/.exec(raw);
      newLine = m ? Number(m[1]) : newLine;
      out.push({ kind: "hunk", text: raw, newLine: null });
    } else if (raw.startsWith("+")) {
      out.push({ kind: "add", text: raw.slice(1), newLine });
      newLine += 1;
    } else if (raw.startsWith("-")) {
      out.push({ kind: "del", text: raw.slice(1), newLine: null });
    } else if (raw.startsWith("\\")) {
      continue; // "\ No newline at end of file"
    } else {
      out.push({ kind: "ctx", text: raw.startsWith(" ") ? raw.slice(1) : raw, newLine });
      newLine += 1;
    }
  }
  return out;
}

const rangeOf = (f: Finding): [number, number] | null =>
  f.line_number ? [f.line_number, Math.max(f.line_number, f.end_line ?? f.line_number)] : null;

/* ---- inline review card (rendered directly under the affected lines) ---- */
function InlineCard({
  finding,
  reviewId,
  repoId,
  currentCode,
  fileUrl,
  onStatus,
  onClose,
}: {
  finding: Finding;
  reviewId: string;
  repoId: string;
  currentCode: string | null;
  fileUrl: string | null;
  onStatus: (id: string, status: Finding["status"]) => void;
  onClose: () => void;
}) {
  const f = finding;
  const range = rangeOf(f);
  const problematic = f.problematic_code ?? currentCode;
  const where = range ? (range[0] === range[1] ? `line ${range[0]}` : `lines ${range[0]}-${range[1]}`) : "line unknown";
  return (
    <div className={`my-2 ml-2 mr-2 max-w-full min-w-0 overflow-hidden rounded-card border-l-4 sm:ml-10 sm:mr-3 ${sevBorder[f.severity] ?? "border-line"} border border-line bg-card font-sans shadow-sm`}>
      <div className="flex flex-wrap items-center gap-2 border-b border-line px-4 py-2.5">
        <Badge tone={sevTone[f.severity] ?? "neutral"}>{f.severity}</Badge>
        <span className="text-[14px] font-semibold text-ink">{f.title}</span>
        <span className="font-mono text-[11px] text-ink-muted">{f.file_path} · {where} · {f.issue_type}</span>
        {f.source === "static" ? <Badge tone="neutral">deterministic · {f.rule}</Badge> : <Badge tone="primary">AI</Badge>}
        {f.needs_verification ? <Badge tone="warning"><AlertTriangle className="mr-1 inline size-3" aria-hidden />needs verification</Badge> : null}
        <Badge tone="neutral" className="ml-auto">{f.status.replace("_", " ")}</Badge>
        <button type="button" aria-label="close" onClick={onClose} className="rounded p-1 text-ink-muted hover:bg-white/5 hover:text-ink"><X className="size-3.5" aria-hidden /></button>
      </div>
      <div className="grid gap-4 px-4 py-3 text-sm lg:grid-cols-2">
        <div className="space-y-3">
          <div>
            <p className="eyebrow text-ink-muted">Why this is an issue</p>
            <p className="mt-1 leading-6 text-ink">{f.explanation.what}{f.explanation.why ? ` ${f.explanation.why}` : ""}</p>
            {f.explanation.impact ? <p className="mt-1 text-[12px] leading-5 text-ink-muted"><span className="font-medium text-ink">Impact:</span> {f.explanation.impact}</p> : null}
            {f.explanation.where ? <p className="mt-1 font-mono text-[11px] text-ink-muted">{f.explanation.where}</p> : null}
          </div>
          {f.evidence.length ? (
            <p className="font-mono text-[11px] text-ink-muted">evidence: {f.evidence.join(", ")}</p>
          ) : null}
          <div className="flex flex-wrap gap-2">
            <Button variant="secondary" size="sm" disabled={f.status === "resolved"} onClick={() => onStatus(f.id, "resolved")}><Check className="size-3.5" aria-hidden /> Mark resolved</Button>
            <Button variant="ghost" size="sm" disabled={f.status === "dismissed"} onClick={() => onStatus(f.id, "dismissed")}>Dismiss</Button>
            {f.status !== "open" ? <Button variant="ghost" size="sm" onClick={() => onStatus(f.id, "open")}>Reopen</Button> : null}
            {fileUrl ? (
              <a href={fileUrl} target="_blank" rel="noreferrer" className="inline-flex h-8 items-center gap-1 px-2 text-[13px] text-primary hover:underline">open on GitHub <ExternalLink className="size-3" aria-hidden /></a>
            ) : null}
          </div>
        </div>
        <div className="space-y-3">
          <div>
            <p className="eyebrow text-ink-muted">Current code</p>
            {problematic !== null && problematic !== undefined ? (
              <pre className={`mt-1 max-w-full overflow-x-auto rounded-control border border-line ${sevRow[f.severity] ?? ""} px-3 py-2 font-mono text-[12px] leading-5 text-ink`}>
                {problematic.split("\n").map((l, i) => <div key={i}>{highlightLine(l)}</div>)}
              </pre>
            ) : (
              <p className="mt-1 text-[12px] text-ink-muted">No exact line recorded for this finding, so the code cannot be pinned. Treat as needing verification.</p>
            )}
          </div>
          <div>
            <p className="eyebrow text-ink-muted">Fixed code</p>
            {f.fixed_code === "" ? (
              <p className="mt-1 rounded-control border border-success/30 bg-success-soft px-3 py-2 font-mono text-[12px] text-ink">Remove {range && range[0] !== range[1] ? "these lines" : "this line"}.</p>
            ) : f.fixed_code ? (
              <pre className="mt-1 max-w-full overflow-x-auto rounded-control border border-success/30 bg-success-soft px-3 py-2 font-mono text-[12px] leading-5 text-ink">
                {f.fixed_code.split("\n").map((l, i) => <div key={i}>{highlightLine(l)}</div>)}
              </pre>
            ) : f.suggested_fix ? (
              <p className="mt-1 rounded-control border border-line bg-surface px-3 py-2 text-[13px] leading-5 text-ink">{f.suggested_fix}</p>
            ) : (
              <p className="mt-1 text-[12px] text-ink-muted">No concrete replacement proposed.</p>
            )}
            {f.fixed_code && f.suggested_fix ? <p className="mt-1 text-[12px] text-ink-muted">{f.suggested_fix}</p> : null}
          </div>
        </div>
      </div>
      <div className="px-4 pb-3">
        <FixPanel finding={f} reviewId={reviewId} repoId={repoId} />
      </div>
    </div>
  );
}

/**
 * CodeRabbit-style inline review: the reviewed code live from GitHub, every finding highlighted on
 * its exact start_line..end_line with a gutter marker, and a review card opening right under the
 * affected lines (why, current code, fixed code). Diff tab = what changed; File tab = whole file.
 */
export function CodeViewer({
  reviewId,
  repoId,
  findings,
  focusId,
  repoHtmlUrl,
  headRef,
  onStatus,
}: {
  reviewId: string;
  repoId: string;
  findings: Finding[];
  focusId: string | null;
  repoHtmlUrl?: string | null;
  headRef?: string | null;
  onStatus: (id: string, status: Finding["status"]) => void;
}) {
  const { request } = useApi();
  const [activePath, setActivePath] = useState<string | null>(null);
  const [mode, setMode] = useState<Mode>("diff");
  const [openIds, setOpenIds] = useState<Set<string>>(new Set());

  const files = useQuery({
    queryKey: ["review-files", reviewId],
    queryFn: () => request<ReviewFiles>(`/api/pr/${reviewId}/files`),
    staleTime: 60_000,
  });
  const items = useMemo(() => files.data?.items ?? [], [files.data]);
  const paths = useMemo(() => {
    const set = new Set(items.map((f) => f.path));
    for (const f of findings) set.add(f.file_path); // findings in context files that GitHub did not return
    return Array.from(set);
  }, [items, findings]);
  const active: ReviewFile | undefined = items.find((f) => f.path === (activePath ?? paths[0]));
  const activeP = activePath ?? paths[0] ?? null;
  const visible = useMemo(() => findings.filter((f) => f.status !== "dismissed"), [findings]);
  const forFile = (path: string) => visible.filter((f) => f.file_path === path);
  const fileUrl = (path: string, line: number | null) => (repoHtmlUrl ? `${repoHtmlUrl}/blob/${headRef ?? files.data?.ref ?? "HEAD"}/${path}${line ? `#L${line}` : ""}` : null);

  // line -> findings covering it (start..end), for the active file
  const coverage = useMemo(() => {
    const map = new Map<number, Finding[]>();
    if (!activeP) return map;
    for (const f of forFile(activeP)) {
      const r = rangeOf(f);
      if (!r) continue;
      for (let n = r[0]; n <= r[1]; n++) map.set(n, [...(map.get(n) ?? []), f]);
    }
    return map;
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [activeP, visible]);
  const endsAt = (n: number) => forFile(activeP ?? "").filter((f) => rangeOf(f)?.[1] === n && openIds.has(f.id));
  const unanchored = activeP ? forFile(activeP).filter((f) => !rangeOf(f)) : [];

  const toggle = (id: string) =>
    setOpenIds((s) => {
      const n = new Set(s);
      if (n.has(id)) n.delete(id);
      else n.add(id);
      return n;
    });

  // follow the finding selected in the side list: switch file, open its card, scroll to it
  useEffect(() => {
    if (!focusId) return;
    const f = findings.find((x) => x.id === focusId);
    if (!f) return;
    setActivePath(f.file_path);
    setOpenIds((s) => new Set(s).add(f.id));
    const r = rangeOf(f);
    const t = window.setTimeout(() => {
      const el = document.getElementById(r ? `${mode}-L${r[0]}` : `card-${f.id}`);
      el?.scrollIntoView({ block: "center", behavior: "smooth" });
    }, 80);
    return () => window.clearTimeout(t);
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [focusId]);
  useEffect(() => {
    if (active && !active.patch) setMode("file");
  }, [active]);

  const lineText = (path: string, n: number) => {
    const f = items.find((x) => x.path === path);
    return f?.content ? (f.content.split("\n")[n - 1] ?? "") : null;
  };
  const sliceCode = (f: Finding): string | null => {
    const r = rangeOf(f);
    if (!r) return null;
    const lines: string[] = [];
    for (let n = r[0]; n <= r[1]; n++) {
      const t = lineText(f.file_path, n);
      if (t === null) return null;
      lines.push(t);
    }
    return lines.join("\n");
  };

  type Row = { key: string | number; newLine: number | null; kind: "hunk" | "add" | "del" | "ctx"; text: string };
  type Segment = { kind: "code"; rows: Row[] } | { kind: "cards"; cards: Finding[] };

  /**
   * Split the file into runs of code and the cards that follow them. Code runs scroll
   * horizontally on their own; cards are laid out at the width of the pane. Rendering both in
   * one table made the card inherit the table's intrinsic (longest-line) width and overflow.
   */
  const toSegments = (rows: Row[]): Segment[] => {
    const segments: Segment[] = [];
    let run: Row[] = [];
    for (const row of rows) {
      run.push(row);
      const cards = row.newLine ? endsAt(row.newLine) : [];
      if (cards.length) {
        segments.push({ kind: "code", rows: run });
        segments.push({ kind: "cards", cards });
        run = [];
      }
    }
    if (run.length) segments.push({ kind: "code", rows: run });
    return segments;
  };

  const codeTable = (rows: Row[], key: string) => (
    <div key={key} className="overflow-x-auto">
      <table className="w-max min-w-full border-collapse">
        <tbody>
          {rows.map((l) => {
            const hits = l.newLine ? (coverage.get(l.newLine) ?? []) : [];
            const w = worst(hits);
            const rowBg = w
              ? sevRow[w]
              : l.kind === "add"
                ? "bg-success/10"
                : l.kind === "del"
                  ? "bg-sev-high/10"
                  : l.kind === "hunk"
                    ? "bg-white/5"
                    : "";
            return (
              <tr
                key={l.key}
                id={l.newLine ? `${mode}-L${l.newLine}` : undefined}
                className={`${rowBg} ${hits.length ? "cursor-pointer hover:brightness-110" : ""}`}
                onClick={() => hits.forEach((h) => toggle(h.id))}
              >
                <td className="w-10 select-none border-r border-line pr-2 text-right text-ink-muted/60">{l.newLine ?? ""}</td>
                <td className="w-6 select-none text-center" title={hits.map((h) => `${h.severity}: ${h.title}`).join("\n")}>
                  {w ? <span className={`inline-block size-2 rounded-full ${sevDot[w]}`} aria-label={`${w} finding`} /> : <span className="text-ink-muted">{l.kind === "add" ? "+" : l.kind === "del" ? "\u2212" : ""}</span>}
                </td>
                <td className="whitespace-pre px-2 text-ink">{l.kind === "hunk" ? <span className="text-ink-muted">{l.text}</span> : highlightLine(l.text)}</td>
              </tr>
            );
          })}
        </tbody>
      </table>
    </div>
  );

  const renderFile = (rows: Row[]) =>
    toSegments(rows).map((seg, i) =>
      seg.kind === "code" ? (
        codeTable(seg.rows, `code-${i}`)
      ) : (
        <div key={`cards-${i}`} className="font-sans">
          {seg.cards.map((f) => (
            <div key={f.id} id={`card-${f.id}`}>
              <InlineCard
                finding={f}
                reviewId={reviewId}
                repoId={repoId}
                currentCode={sliceCode(f)}
                fileUrl={fileUrl(f.file_path, f.line_number)}
                onStatus={onStatus}
                onClose={() => toggle(f.id)}
              />
            </div>
          ))}
        </div>
      ),
    );

  return (
    <section className="overflow-hidden rounded-card border border-line bg-card">
      <div className="flex flex-wrap items-center gap-2 border-b border-line px-4 py-3">
        <Code2 className="size-4 text-ink-muted" aria-hidden />
        <p className="text-[13px] font-semibold text-ink">Inline review</p>
        <span className="font-mono text-[11px] text-ink-muted">
          {files.data ? `live from GitHub · ${files.data.ref.slice(0, 7)} · ${paths.length} files · ${visible.length} findings` : "live from GitHub"}
        </span>
        <span className="ml-auto flex items-center gap-2">
          {active?.patch ? (
            <div className="inline-flex rounded-control border border-line bg-surface p-0.5" role="tablist">
              {(["diff", "file"] as Mode[]).map((m) => (
                <button key={m} type="button" role="tab" aria-selected={mode === m} onClick={() => setMode(m)} className={`h-7 rounded-[4px] px-3 text-[12px] font-medium ${mode === m ? "bg-card text-ink shadow-sm" : "text-ink-muted hover:text-ink"}`}>
                  {m === "diff" ? "Diff" : "File"}
                </button>
              ))}
            </div>
          ) : null}
          <Button variant="ghost" size="sm" onClick={() => files.refetch()} loading={files.isFetching}><RefreshCw className="size-3.5" aria-hidden /> Refresh</Button>
        </span>
      </div>

      {files.isPending ? (
        <p className="px-4 py-8 text-center text-sm text-ink-muted">Fetching the reviewed files from GitHub…</p>
      ) : files.error ? (
        <div className="p-4"><Notice tone="danger">{files.error instanceof ApiError ? files.error.message : "Could not load files."}</Notice></div>
      ) : paths.length === 0 ? (
        <p className="px-4 py-8 text-center text-sm text-ink-muted">No files recorded for this review.</p>
      ) : (
        <div className={`grid min-w-0 ${paths.length > 1 ? "lg:grid-cols-[220px_minmax(0,1fr)]" : "grid-cols-1"}`}>
          {/* file list with per-file severity counts */}
          <ul className={`flex max-h-40 gap-2 overflow-auto border-b border-line p-2 lg:max-h-[640px] lg:flex-col lg:gap-0 lg:divide-y lg:divide-line lg:border-b-0 lg:border-r lg:p-0 ${paths.length > 1 ? "" : "hidden"}`}>
            {paths.map((p) => {
              const fs = forFile(p);
              const counts = fs.reduce<Record<string, number>>((acc, f) => ({ ...acc, [f.severity]: (acc[f.severity] ?? 0) + 1 }), {});
              const meta = items.find((x) => x.path === p);
              return (
                <li key={p} className="shrink-0 lg:shrink">
                  <button type="button" onClick={() => setActivePath(p)} className={`flex w-full shrink-0 items-center gap-2 rounded-control px-3 py-2 text-left hover:bg-white/5 lg:rounded-none ${activeP === p ? "bg-white/8" : ""}`}>
                    <span className="min-w-0 flex-1 truncate font-mono text-[12px] text-ink">{p}</span>
                    <span className="flex items-center gap-1.5 font-mono text-[10px]">
                      {Object.keys(SEV_ORDER).filter((s) => counts[s]).map((s) => (
                        <span key={s} className={`inline-flex items-center gap-0.5 ${sevText[s]}`}><span className={`inline-block size-1.5 rounded-full ${sevDot[s]}`} />{counts[s]}</span>
                      ))}
                      {meta?.patch ? <span className="hidden text-ink-muted lg:inline"><span className="text-success">+{meta.additions}</span> <span className="text-sev-high">−{meta.deletions}</span></span> : null}
                    </span>
                  </button>
                </li>
              );
            })}
          </ul>

          <div className="min-w-0">
            <div className="flex flex-wrap items-center gap-2 border-b border-line px-3 py-2">
              <FileDiff className="size-3.5 text-ink-muted" aria-hidden />
              <span className="truncate font-mono text-[12px] text-ink">{activeP}</span>
              {active ? <Badge tone={statusTone[active.status] ?? "neutral"}>{active.status}</Badge> : <Badge tone="neutral">context file</Badge>}
              {active?.truncated ? <Badge tone="warning">truncated</Badge> : null}
              {activeP && forFile(activeP).length ? (
                <Button variant="ghost" size="sm" onClick={() => setOpenIds(new Set(forFile(activeP).map((f) => f.id)))}>Open all {forFile(activeP).length} cards</Button>
              ) : null}
              {activeP && fileUrl(activeP, null) ? (
                <a href={fileUrl(activeP, null) as string} target="_blank" rel="noreferrer" className="ml-auto inline-flex items-center gap-1 text-[12px] text-primary hover:underline">open file on GitHub <ExternalLink className="size-3" aria-hidden /></a>
              ) : null}
            </div>

            {unanchored.length ? (
              <div className="border-b border-line bg-surface px-3 py-2">
                <p className="eyebrow mb-1 text-ink-muted">Findings without an exact line ({unanchored.length})</p>
                {unanchored.map((f) => (
                  <div key={f.id} id={`card-${f.id}`}>
                    {openIds.has(f.id) ? (
                      <InlineCard finding={f} reviewId={reviewId} repoId={repoId} currentCode={null} fileUrl={fileUrl(f.file_path, null)} onStatus={onStatus} onClose={() => toggle(f.id)} />
                    ) : (
                      <button type="button" onClick={() => toggle(f.id)} className="flex items-center gap-2 py-1 text-left text-[13px] text-ink hover:text-primary">
                        <span className={`inline-block size-2 rounded-full ${sevDot[f.severity]}`} /> {f.title}
                      </button>
                    )}
                  </div>
                ))}
              </div>
            ) : null}

            <div className="max-h-[70vh] overflow-y-auto bg-surface font-mono text-[12px] leading-5 lg:max-h-[640px]">
              {active?.binary ? (
                <p className="px-4 py-6 text-ink-muted">Binary or generated file - not shown.</p>
              ) : mode === "diff" && active?.patch ? (
                renderFile(parsePatch(active.patch).map((l, i) => ({ ...l, key: i })))
              ) : active?.content !== null && active?.content !== undefined ? (
                renderFile(
                  active.content.split("\n").map((text, i) => ({
                    key: i + 1,
                    newLine: i + 1,
                    kind: "ctx" as const,
                    text,
                  })),
                )
              ) : (
                <p className="px-4 py-6 text-ink-muted">File content unavailable at this ref - open it on GitHub.</p>
              )}
            </div>
          </div>
        </div>
      )}
    </section>
  );
}

