"use client";

import { useMutation, useQuery } from "@tanstack/react-query";
import { BookOpen, Check, Download, FileCode2, Loader2, Trash2, Wand2 } from "lucide-react";
import { useEffect, useState } from "react";

import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import { Markdown } from "@/components/ui/markdown";
import { Notice } from "@/components/ui/notice";
import { ApiError } from "@/lib/api";
import { downloadExport } from "@/lib/download";
import type { DocList, GeneratedDoc, Job, Repository } from "@/lib/types";
import { useApi } from "@/lib/use-api";
import { formatRelative } from "@/lib/utils";

type Kind = "readme" | "api";

/**
 * Generate a README or API reference from the stored repository analysis, review it, approve it,
 * and export it. Facts come from the analysis; only the prose is AI-written, and it stays a
 * labelled draft until a human approves it (FR-E1).
 */
export function DocsPanel({ repos, initialDocs }: { repos: Repository[]; initialDocs: GeneratedDoc[] }) {
  const { request } = useApi();
  const analyzed = repos.filter((r) => r.analysis_status === "done");
  const [repoId, setRepoId] = useState(analyzed[0]?.id ?? "");
  const [kind, setKind] = useState<Kind>("readme");
  const [selectedId, setSelectedId] = useState<string | null>(initialDocs[0]?.id ?? null);
  const [jobId, setJobId] = useState<string | null>(null);
  const [error, setError] = useState<string | null>(null);

  const docs = useQuery({
    queryKey: ["docs"],
    queryFn: () => request<DocList>("/api/docs"),
    initialData: { items: initialDocs },
    staleTime: 15_000,
  });
  const items = docs.data?.items ?? [];
  const selectedSummary = items.find((d) => d.id === selectedId) ?? items[0];

  const detail = useQuery({
    queryKey: ["doc", selectedSummary?.id],
    queryFn: () => request<GeneratedDoc>(`/api/docs/${selectedSummary?.id}`),
    enabled: Boolean(selectedSummary?.id),
  });
  const doc = detail.data ?? selectedSummary;

  const generate = useMutation({
    mutationFn: () => request<Job>("/api/docs/generate", { method: "POST", body: { repo_id: repoId, kind } }),
    onMutate: () => setError(null),
    onSuccess: (job) => {
      if (job.status === "failed") setError(job.error ?? "Generation failed");
      else if (job.status === "done") {
        setSelectedId((job.result?.doc_id as string) ?? null);
        docs.refetch();
      } else setJobId(job.id);
    },
    onError: (e) => setError(e instanceof ApiError ? e.message : "Could not start generation."),
  });

  const job = useQuery({
    queryKey: ["job", jobId],
    queryFn: () => request<Job>(`/api/jobs/${jobId}`),
    enabled: Boolean(jobId),
    refetchInterval: (q) => (q.state.data?.status === "done" || q.state.data?.status === "failed" ? false : 1000),
  });
  useEffect(() => {
    const j = job.data;
    if (!j) return;
    if (j.status === "done") {
      setSelectedId((j.result?.doc_id as string) ?? null);
      setJobId(null);
      docs.refetch();
    } else if (j.status === "failed") {
      setError(j.error ?? "Generation failed");
      setJobId(null);
    }
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [job.data]);

  const approve = useMutation({
    mutationFn: (id: string) => request<GeneratedDoc>(`/api/docs/${id}/approve`, { method: "POST" }),
    onSuccess: () => {
      detail.refetch();
      docs.refetch();
    },
    onError: (e) => setError(e instanceof ApiError ? e.message : "Could not approve."),
  });
  const remove = useMutation({
    mutationFn: (id: string) => request<void>(`/api/docs/${id}`, { method: "DELETE" }),
    onSuccess: () => {
      setSelectedId(null);
      docs.refetch();
    },
    onError: (e) => setError(e instanceof ApiError ? e.message : "Could not delete."),
  });

  const busy = generate.isPending || Boolean(jobId);

  if (analyzed.length === 0) {
    return (
      <Notice tone="info" title="Analyze a repository first">
        Documentation is built from the stored repository graph. Open a repository and run Analyze - it takes under a minute.
      </Notice>
    );
  }

  return (
    <div className="space-y-4">
      <section className="rounded-card border border-line bg-card">
        <div className="flex flex-wrap items-center gap-3 border-b border-line px-5 py-4">
          <div className="min-w-0 flex-1">
            <h2 className="text-[15px] font-semibold text-ink">Generate documentation</h2>
            <p className="text-[13px] text-ink-muted">
              Modules, routes, signatures and commands are read from the analysis. Only the prose is AI-written, and every draft is labelled until you approve it.
            </p>
          </div>
          <select
            value={repoId}
            onChange={(e) => setRepoId(e.target.value)}
            aria-label="Repository"
            className="h-8 w-full min-w-0 max-w-full rounded-control border border-line bg-surface px-2 font-mono text-[13px] text-ink sm:w-auto sm:max-w-[18rem]"
          >
            {analyzed.map((r) => (
              <option key={r.id} value={r.id}>{r.full_name}</option>
            ))}
          </select>
          <div className="inline-flex rounded-control border border-line bg-surface p-0.5" role="tablist">
            {(["readme", "api"] as Kind[]).map((k) => (
              <button
                key={k}
                type="button"
                role="tab"
                aria-selected={kind === k}
                onClick={() => setKind(k)}
                className={`h-7 rounded-[4px] px-3 text-[12px] font-medium ${kind === k ? "bg-card text-ink shadow-sm" : "text-ink-muted hover:text-ink"}`}
              >
                {k === "readme" ? "README" : "API reference"}
              </button>
            ))}
          </div>
          <Button loading={busy} disabled={busy || !repoId} onClick={() => generate.mutate()}>
            <Wand2 className="size-4" aria-hidden /> Generate
          </Button>
        </div>
        {busy ? (
          <p className="flex items-center gap-2 px-5 py-3 font-mono text-[11px] text-ink-muted">
            <Loader2 className="size-3 animate-spin" aria-hidden /> {job.data?.message ?? "queued"}
          </p>
        ) : null}
        {error ? <div className="px-5 py-3"><Notice tone="danger">{error}</Notice></div> : null}
      </section>

      <div className="grid gap-4 lg:grid-cols-[280px_minmax(0,1fr)]">
        <aside className="overflow-hidden rounded-card border border-line bg-card">
          <p className="eyebrow border-b border-line px-4 py-3 text-ink-muted">Documents · {items.length}</p>
          {items.length === 0 ? (
            <p className="px-4 py-8 text-center text-sm text-ink-muted">Nothing generated yet.</p>
          ) : (
            <ul className="max-h-[560px] divide-y divide-line overflow-auto">
              {items.map((d) => (
                <li key={d.id}>
                  <button
                    type="button"
                    onClick={() => setSelectedId(d.id)}
                    className={`flex w-full items-start gap-2 px-4 py-3 text-left hover:bg-white/5 ${doc?.id === d.id ? "bg-white/8" : ""}`}
                  >
                    {d.kind === "api" ? <FileCode2 className="mt-0.5 size-4 text-ink-muted" aria-hidden /> : <BookOpen className="mt-0.5 size-4 text-ink-muted" aria-hidden />}
                    <span className="min-w-0 flex-1">
                      <span className="block truncate text-[13px] font-medium text-ink">{d.title}</span>
                      <span className="block truncate font-mono text-[11px] text-ink-muted">
                        {d.kind} · {formatRelative(d.created_at)}
                      </span>
                    </span>
                    <Badge tone={d.status === "approved" ? "success" : "info"}>{d.status}</Badge>
                  </button>
                </li>
              ))}
            </ul>
          )}
        </aside>

        <section className="min-w-0 rounded-card border border-line bg-card">
          {!doc ? (
            <p className="px-5 py-10 text-center text-sm text-ink-muted">Select a document, or generate one.</p>
          ) : (
            <>
              <div className="flex flex-wrap items-center gap-2 border-b border-line px-5 py-3">
                <span className="truncate text-[14px] font-semibold text-ink">{doc.title}</span>
                <Badge tone={doc.status === "approved" ? "success" : "info"}>{doc.status}</Badge>
                <span className="font-mono text-[11px] text-ink-muted">
                  {doc.model} · {doc.analysis_ref?.slice(0, 12)} · {doc.tokens_prompt + doc.tokens_completion} tokens
                </span>
                <span className="ml-auto flex flex-wrap gap-2">
                  {doc.status === "draft" ? (
                    <Button size="sm" loading={approve.isPending} onClick={() => approve.mutate(doc.id)}>
                      <Check className="size-3.5" aria-hidden /> Approve
                    </Button>
                  ) : null}
                  {(["md", "html", "pdf"] as const).map((fmt) => (
                    <Button
                      key={fmt}
                      size="sm"
                      variant="secondary"
                      onClick={() =>
                        downloadExport(request, `/api/docs/${doc.id}/export?format=${fmt}`, `kio-${doc.kind}.${fmt}`).catch((e) =>
                          setError(e instanceof ApiError ? e.message : "Export failed."),
                        )
                      }
                    >
                      <Download className="size-3.5" aria-hidden /> {fmt.toUpperCase()}
                    </Button>
                  ))}
                  <Button size="sm" variant="ghost" loading={remove.isPending} onClick={() => remove.mutate(doc.id)}>
                    <Trash2 className="size-3.5" aria-hidden />
                  </Button>
                </span>
              </div>
              {doc.llm_error ? (
                <div className="px-5 pt-3">
                  <Notice tone="warning" title="AI prose was unavailable for this run">
                    {doc.llm_error}. Everything below is drawn from the repository analysis and is unaffected.
                  </Notice>
                </div>
              ) : null}
              <div className="max-h-[640px] overflow-auto px-5 py-4">
                <Markdown source={doc.content_md} />
              </div>
            </>
          )}
        </section>
      </div>
    </div>
  );
}
