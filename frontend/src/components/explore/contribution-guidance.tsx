"use client";

import { useMutation } from "@tanstack/react-query";
import { AlertTriangle, Check, Copy, ExternalLink, HelpCircle, Loader2, X } from "lucide-react";
import { useEffect, useState } from "react";

import { Button } from "@/components/ui/shadcn-button";
import { ApiError, apiRequest } from "@/lib/api";
import type { Guidance, GuidanceResponse, Opportunity } from "@/lib/types";

/**
 * Step-by-step guidance for one open issue (FR-F6).
 *
 * The plan comes from the backend, which builds it from the repository's real structure;
 * nothing here invents a path or a command. Rendered as a sheet: full-screen on a phone,
 * a side panel from `sm` up.
 */
export function GuidancePanel({
  repo,
  issue,
  onClose,
}: {
  repo: string;
  issue: Opportunity;
  onClose: () => void;
}) {
  const generate = useMutation({
    mutationFn: (force: boolean) =>
      apiRequest<GuidanceResponse>("/api/contributions/guidance", {
        method: "POST",
        body: { repo_url: repo, issue_number: issue.number, force },
      }),
  });

  useEffect(() => {
    generate.mutate(false);
    // one request per issue; the backend serves repeats from its cache
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [repo, issue.number]);

  useEffect(() => {
    const onKey = (e: KeyboardEvent) => {
      if (e.key === "Escape") onClose();
    };
    window.addEventListener("keydown", onKey);
    return () => window.removeEventListener("keydown", onKey);
  }, [onClose]);

  const error = generate.error instanceof ApiError ? generate.error : null;
  const g = generate.data?.guidance;

  return (
    <div className="fixed inset-0 z-50 flex justify-end">
      <button
        type="button"
        aria-label="Close guidance"
        onClick={onClose}
        className="absolute inset-0 bg-background/80 backdrop-blur-sm"
      />
      <aside
        role="dialog"
        aria-modal="true"
        aria-label={`Contribution guidance for issue ${issue.number}`}
        className="relative flex h-full w-full flex-col border-l border-border bg-card shadow-2xl sm:max-w-xl lg:max-w-2xl"
      >
        <header className="flex items-start justify-between gap-3 border-b border-border px-4 py-3 sm:px-6">
          <div className="min-w-0">
            <p className="font-mono text-[11px] uppercase tracking-widest text-primary">
              How to contribute
            </p>
            <h2 className="mt-1 truncate text-sm font-medium text-foreground sm:text-base">
              #{issue.number} {issue.title}
            </h2>
          </div>
          <button
            type="button"
            onClick={onClose}
            aria-label="Close"
            className="shrink-0 rounded-md p-1 text-muted-foreground hover:bg-secondary hover:text-foreground"
          >
            <X className="size-4" aria-hidden />
          </button>
        </header>

        <div className="min-h-0 flex-1 overflow-y-auto px-4 py-4 sm:px-6">
          {generate.isPending ? (
            <p className="flex items-center gap-2 text-sm text-muted-foreground">
              <Loader2 className="size-4 animate-spin" aria-hidden /> Reading the repository
              structure…
            </p>
          ) : null}

          {error ? (
            <div role="alert" className="rounded-lg border border-sev-high/30 bg-sev-high/10 px-4 py-3">
              <p className="text-sm font-medium text-foreground">{error.message}</p>
              <Button variant="outline" size="sm" className="mt-3" onClick={() => generate.mutate(false)}>
                Try again
              </Button>
            </div>
          ) : null}

          {g ? <GuidanceBody g={g} /> : null}
        </div>

        {g ? (
          <footer className="flex flex-wrap items-center justify-between gap-2 border-t border-border px-4 py-3 sm:px-6">
            <p className="font-mono text-[10px] text-muted-foreground">
              {g.ai_generated
                ? "Plan built from the repository structure; notes are AI-generated."
                : "Plan built from the repository structure. No model was reachable, so there are no AI notes."}
            </p>
            <div className="flex gap-2">
              <Button variant="outline" size="sm" onClick={() => generate.mutate(true)} disabled={generate.isPending}>
                Regenerate
              </Button>
              <Button size="sm" asChild>
                <a href={g.issue.url} target="_blank" rel="noreferrer">
                  Open issue <ExternalLink className="size-3.5" aria-hidden />
                </a>
              </Button>
            </div>
          </footer>
        ) : null}
      </aside>
    </div>
  );
}

function GuidanceBody({ g }: { g: Guidance }) {
  return (
    <div className="space-y-5">
      <p className="text-sm text-foreground">{g.summary}</p>

      {g.where_to_look.length ? (
        <section>
          <p className="font-mono text-[11px] uppercase tracking-widest text-muted-foreground">
            Where to look
          </p>
          <ul className="mt-1.5 flex flex-wrap gap-1.5">
            {g.where_to_look.map((p) => (
              <li key={p}>
                <a
                  href={`${g.repo.html_url}/tree/${g.repo.default_branch}/${p}`}
                  target="_blank"
                  rel="noreferrer"
                  className="inline-block rounded-md border border-border bg-background px-2 py-0.5 font-mono text-[11px] text-foreground hover:border-primary/50"
                >
                  {p}
                </a>
              </li>
            ))}
          </ul>
        </section>
      ) : null}

      <ol className="space-y-4">
        {g.steps.map((s, i) => (
          <li key={s.id} className="rounded-lg border border-border bg-background/40 p-3 sm:p-4">
            <div className="flex items-baseline gap-2">
              <span className="font-mono text-xs text-primary">{String(i + 1).padStart(2, "0")}</span>
              <h3 className="text-sm font-medium text-foreground">{s.title}</h3>
            </div>
            <p className="mt-1.5 text-sm text-muted-foreground">{s.detail}</p>
            {s.note ? (
              <p className="mt-1.5 border-l-2 border-primary/40 pl-2.5 text-sm text-foreground">{s.note}</p>
            ) : null}

            {s.commands.length ? <CommandBlock commands={s.commands} /> : null}

            {s.paths.length ? (
              <ul className="mt-2 flex flex-wrap gap-1">
                {s.paths.map((p) => (
                  <li
                    key={p}
                    className="rounded border border-border px-1.5 py-px font-mono text-[10px] text-muted-foreground"
                  >
                    {p}
                  </li>
                ))}
              </ul>
            ) : null}
          </li>
        ))}
      </ol>

      {g.pitfalls.length ? (
        <section>
          <p className="flex items-center gap-1.5 font-mono text-[11px] uppercase tracking-widest text-amber">
            <AlertTriangle className="size-3.5" aria-hidden /> Watch out for
          </p>
          <ul className="mt-1.5 space-y-1">
            {g.pitfalls.map((t) => (
              <li key={t} className="text-sm text-muted-foreground">
                {t}
              </li>
            ))}
          </ul>
        </section>
      ) : null}

      {g.questions.length ? (
        <section>
          <p className="flex items-center gap-1.5 font-mono text-[11px] uppercase tracking-widest text-muted-foreground">
            <HelpCircle className="size-3.5" aria-hidden /> Worth asking first
          </p>
          <ul className="mt-1.5 space-y-1">
            {g.questions.map((t) => (
              <li key={t} className="text-sm text-muted-foreground">
                {t}
              </li>
            ))}
          </ul>
        </section>
      ) : null}
    </div>
  );
}

function CommandBlock({ commands }: { commands: string[] }) {
  const [copied, setCopied] = useState(false);
  const copy = async () => {
    try {
      await navigator.clipboard.writeText(commands.join("\n"));
      setCopied(true);
      setTimeout(() => setCopied(false), 1500);
    } catch {
      setCopied(false);
    }
  };

  return (
    <div className="mt-2 rounded-md border border-border bg-background">
      <div className="flex items-center justify-between border-b border-border px-2 py-1">
        <span className="font-mono text-[10px] uppercase tracking-widest text-muted-foreground">shell</span>
        <button
          type="button"
          onClick={copy}
          className="inline-flex items-center gap-1 rounded px-1.5 py-0.5 font-mono text-[10px] text-muted-foreground hover:text-foreground"
        >
          {copied ? <Check className="size-3" aria-hidden /> : <Copy className="size-3" aria-hidden />}
          {copied ? "copied" : "copy"}
        </button>
      </div>
      <pre className="overflow-x-auto px-2.5 py-2 font-mono text-[11px] leading-relaxed text-foreground">
        {commands.join("\n")}
      </pre>
    </div>
  );
}
