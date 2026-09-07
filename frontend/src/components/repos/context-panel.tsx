"use client";

import { useMutation } from "@tanstack/react-query";
import { ChevronDown, ExternalLink, Loader2 } from "lucide-react";
import { useState } from "react";

import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import { Notice } from "@/components/ui/notice";
import { ApiError } from "@/lib/api";
import type { ContextResult } from "@/lib/types";
import { useApi } from "@/lib/use-api";

const modeTone: Record<string, "success" | "warning" | "neutral"> = {
  full: "success",
  signatures: "warning",
  not_sent: "neutral",
};

/** Live Context Engine (FR-C5): pick a PR, see exactly what KIO would send to the model and why. */
export function ContextPanel({
  repoId,
  analyzed,
}: {
  repoId: string;
  analyzed: boolean;
}) {
  const { request } = useApi();
  const [pr, setPr] = useState("");
  const [showText, setShowText] = useState(false);

  const run = useMutation({
    mutationFn: (pr_number: number) =>
      request<ContextResult>("/api/pr/context", {
        method: "POST",
        body: { repo_id: repoId, pr_number },
      }),
  });
  const error = run.error instanceof ApiError ? run.error : null;
  const ctx = run.data;

  return (
    <section className="rounded-card border border-line bg-card">
      <div className="flex flex-wrap items-center justify-between gap-3 border-b border-line px-5 py-4">
        <div>
          <h2 className="text-[15px] font-semibold text-ink">Context Engine</h2>
          <p className="text-[13px] text-ink-muted">
            Deterministic retrieval for a pull request - the exact context a
            review would get, with reasons and budget.
          </p>
        </div>
        <form
          className="flex items-center gap-2"
          onSubmit={(e) => {
            e.preventDefault();
            const n = Number(pr);
            if (n > 0) run.mutate(n);
          }}
        >
          <input
            value={pr}
            onChange={(e) => setPr(e.target.value.replace(/\D/g, ""))}
            inputMode="numeric"
            placeholder="PR #"
            aria-label="Pull request number"
            className="h-8 w-24 rounded-control border border-line bg-surface px-2 font-mono text-[13px] text-ink outline-none focus:border-primary"
          />
          <Button
            size="sm"
            type="submit"
            disabled={!analyzed || !pr || run.isPending}
          >
            {run.isPending ? (
              <Loader2 className="size-3.5 animate-spin" aria-hidden />
            ) : null}{" "}
            Retrieve context
          </Button>
        </form>
      </div>

      <div className="space-y-5 px-5 py-4">
        {!analyzed ? (
          <Notice tone="info">
            Run repository analysis first - retrieval reads from the stored
            graph, never a live scan.
          </Notice>
        ) : null}
        {error ? (
          <Notice
            tone={error.status === 404 ? "warning" : "danger"}
            title={error.message}
          >
            {error.status === 404 ? "No pull request with that number." : null}
          </Notice>
        ) : null}

        {ctx ? (
          <>
            <div className="flex flex-wrap items-center gap-3 text-sm">
              <a
                href={ctx.pr.html_url ?? "#"}
                target="_blank"
                rel="noreferrer"
                className="inline-flex items-center gap-1 font-medium text-ink hover:text-primary"
              >
                #{ctx.pr.number} {ctx.pr.title}{" "}
                <ExternalLink className="size-3 text-ink-muted" aria-hidden />
              </a>
              <span className="font-mono text-[11px] text-ink-muted">
                head {ctx.pr.head_sha.slice(0, 7)} · {ctx.pr.changed_files}{" "}
                files
              </span>
              <Badge
                tone={ctx.context_quality === "full" ? "success" : "warning"}
              >
                context_quality: {ctx.context_quality}
              </Badge>
              {ctx.budget.diff_split_required ? (
                <Badge tone="warning">diff over budget - per-file review</Badge>
              ) : null}
            </div>

            <div>
              <p className="eyebrow mb-2 text-ink-muted">
                Changed files · symbols hit
              </p>
              <ul className="divide-y divide-line rounded-control border border-line">
                {ctx.changed.map((c) => (
                  <li
                    key={c.path}
                    className="flex flex-wrap items-center gap-3 px-3 py-2 font-mono text-[12px]"
                  >
                    <span
                      className={
                        c.excluded ? "text-ink-muted line-through" : "text-ink"
                      }
                    >
                      {c.path}
                    </span>
                    <span className="text-ink-muted">
                      {c.status} · +{c.added} −{c.removed}
                    </span>
                    {c.excluded ? <Badge tone="neutral">excluded</Badge> : null}
                    {c.symbols.map((s) => (
                      <Badge key={s.name} tone="info">
                        {s.kind} {s.name} L{s.line}–{s.end_line}
                      </Badge>
                    ))}
                  </li>
                ))}
              </ul>
            </div>

            <div>
              <div className="mb-2 flex items-center justify-between">
                <p className="eyebrow text-ink-muted">
                  Budget · {ctx.budget.total_request_tokens.toLocaleString()}{" "}
                  tokens total
                </p>
                <p className="font-mono text-[11px] text-ink-muted">
                  system {ctx.budget.slots.system} · diff{" "}
                  {ctx.budget.slots.diff} · context {ctx.budget.slots.context}/
                  {ctx.budget.slots.context_budget} · response{" "}
                  {ctx.budget.slots.response}
                </p>
              </div>
              <div className="flex h-2 overflow-hidden rounded-full bg-white/10">
                {(["system", "diff", "context", "response"] as const).map(
                  (k, i) => (
                    <span
                      key={k}
                      title={k}
                      style={{
                        width: `${(ctx.budget.slots[k] / ctx.budget.total_request_tokens) * 100}%`,
                        background: [
                          "#7f8797",
                          "#ffc53d",
                          "#1fc7a0",
                          "#5ec8ff",
                        ][i],
                      }}
                    />
                  ),
                )}
              </div>
            </div>

            <div>
              <p className="eyebrow mb-2 text-ink-muted">
                Retrieved context · {ctx.candidates.length} candidates (depth ≤
                2, ≤ 24)
              </p>
              {/* Six columns of paths and reasons: scroll it on a phone rather than crush it. */}
              <div className="overflow-x-auto">
                <table className="w-full min-w-[34rem] text-[12px]">
                  <thead className="text-left font-mono text-[10px] uppercase tracking-wider text-ink-muted">
                    <tr>
                      <th className="py-1 pr-3">file</th>
                      <th className="py-1 pr-3">weight</th>
                      <th className="py-1 pr-3">reason</th>
                      <th className="py-1 pr-3">via</th>
                      <th className="py-1 pr-3">mode</th>
                      <th className="py-1 text-right">tokens</th>
                    </tr>
                  </thead>
                  <tbody className="divide-y divide-line">
                    {ctx.budget.items.map((it) => {
                      const cand = ctx.candidates.find(
                        (c) => c.path === it.path,
                      );
                      return (
                        <tr key={it.path}>
                          <td className="py-1.5 pr-3 font-mono text-ink">
                            {it.path}
                          </td>
                          <td className="py-1.5 pr-3 font-mono text-primary">
                            {it.weight.toFixed(2)}
                          </td>
                          <td className="py-1.5 pr-3 text-ink-muted">
                            {it.reason}
                          </td>
                          <td className="py-1.5 pr-3 font-mono text-ink-muted">
                            {cand?.via ?? ""}
                          </td>
                          <td className="py-1.5 pr-3">
                            <Badge tone={modeTone[it.mode] ?? "neutral"}>
                              {it.mode.replace("_", " ")}
                            </Badge>
                          </td>
                          <td className="py-1.5 text-right font-mono text-ink-muted">
                            {it.tokens}
                          </td>
                        </tr>
                      );
                    })}
                  </tbody>
                </table>
              </div>
            </div>

            <div>
              <button
                type="button"
                onClick={() => setShowText((v) => !v)}
                className="inline-flex items-center gap-1 text-[13px] font-medium text-ink hover:text-primary"
              >
                <ChevronDown
                  className={`size-4 transition-transform ${showText ? "rotate-180" : ""}`}
                  aria-hidden
                />{" "}
                Assembled context (what the model would receive)
              </button>
              {showText ? (
                <pre className="mt-2 max-h-96 overflow-auto rounded-control border border-line bg-surface p-3 font-mono text-[11px] leading-5 text-ink-muted">
                  {ctx.context_text}
                </pre>
              ) : null}
            </div>
          </>
        ) : null}
      </div>
    </section>
  );
}
