"use client";

import { useQuery } from "@tanstack/react-query";
import { AlertTriangle, CheckCircle2, ExternalLink, Loader2, RotateCcw, XCircle } from "lucide-react";
import { useState } from "react";
import type { ReactNode } from "react";

import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import { Notice } from "@/components/ui/notice";
import { ApiError } from "@/lib/api";
import type { Deployment, DeploymentAnalysis } from "@/lib/types";
import { useApi } from "@/lib/use-api";
import { formatRelative } from "@/lib/utils";

const BUILDING_STATES = new Set(["BUILDING", "QUEUED", "INITIALIZING"]);
const FAILED_STATES = new Set(["ERROR", "CANCELED", "BLOCKED"]);

const CONFIDENCE_TONE: Record<string, "success" | "warning" | "neutral"> = {
  high: "success",
  medium: "warning",
  low: "neutral",
};

export function DeploymentDetail({ initial }: { initial: Deployment }) {
  const { request } = useApi();
  const dep = useQuery({
    queryKey: ["deployment", initial.id],
    queryFn: () => request<Deployment>(`/api/deployments/${initial.id}`),
    initialData: initial,
    refetchInterval: (q) => (q.state.data && BUILDING_STATES.has(q.state.data.state) ? 15_000 : false),
  });
  const d = dep.data ?? initial;
  const failed = FAILED_STATES.has(d.state);
  const building = BUILDING_STATES.has(d.state);

  return (
    <div className="space-y-4">
      <StatusHeader deployment={d} />
      {failed ? <AnalysisCard deploymentId={d.id} /> : null}
      {building ? (
        <div className="rounded-card border border-line bg-card px-5 py-4">
          <p className="flex items-center gap-2 text-sm text-ink">
            <Loader2 className="size-4 animate-spin text-sev-medium" aria-hidden />
            Deployment in progress - this updates automatically.
          </p>
        </div>
      ) : null}

      <section className="rounded-card border border-line bg-card">
        <p className="border-b border-line px-5 py-3 text-[12px] font-medium uppercase tracking-[0.08em] text-ink-muted">
          Deployment
        </p>
        <dl className="grid grid-cols-1 gap-4 px-5 py-4 sm:grid-cols-3">
          <Field label="Environment">{d.environment}</Field>
          <Field label="Branch">{d.commit_ref ?? "—"}</Field>
          <Field label="Commit">{d.commit_sha ? d.commit_sha.slice(0, 10) : "—"}</Field>
          <Field label="Framework">{d.framework ?? "—"}</Field>
          <Field label="Created">{formatRelative(d.created_at)}</Field>
        </dl>
        {d.url ? (
          <div className="border-t border-line px-5 py-3">
            <a
              href={d.url}
              target="_blank"
              rel="noreferrer"
              className="inline-flex h-9 items-center gap-2 rounded-control border border-line px-4 text-sm font-medium text-ink transition-colors hover:border-ink-muted/60 hover:bg-white/5"
            >
              <ExternalLink className="size-4" aria-hidden /> View deployment
            </a>
          </div>
        ) : null}
      </section>
    </div>
  );
}

function Field({ label, children }: { label: string; children: ReactNode }) {
  return (
    <div>
      <p className="text-[11px] font-medium uppercase tracking-[0.06em] text-ink-muted">{label}</p>
      <p className="mt-1 text-[13.5px] text-ink">{children}</p>
    </div>
  );
}

function StatusHeader({ deployment: d }: { deployment: Deployment }) {
  if (d.state === "READY") {
    return (
      <div className="flex items-center gap-2 rounded-card border border-success/30 bg-success-soft px-5 py-4">
        <CheckCircle2 className="size-5 text-success" aria-hidden />
        <div>
          <p className="text-[14px] font-semibold text-ink">
            {d.environment === "production" ? "Production ready" : "Preview ready"}
          </p>
          <p className="text-[12.5px] text-ink-muted">Build completed. Deployment ready.</p>
        </div>
      </div>
    );
  }
  if (BUILDING_STATES.has(d.state)) {
    return (
      <div className="flex items-center gap-2 rounded-card border border-line bg-card px-5 py-4">
        <Loader2 className="size-5 animate-spin text-sev-medium" aria-hidden />
        <p className="text-[14px] font-semibold text-ink">Deployment in progress</p>
      </div>
    );
  }
  return (
    <div className="flex items-center gap-2 rounded-card border border-sev-high/30 bg-danger-soft px-5 py-4">
      <XCircle className="size-5 text-sev-high" aria-hidden />
      <p className="text-[14px] font-semibold text-ink">
        Deployment {d.state === "CANCELED" ? "canceled" : "failed"}
      </p>
    </div>
  );
}

function AnalysisCard({ deploymentId }: { deploymentId: string }) {
  const { request } = useApi();
  const [attempt, setAttempt] = useState(0);
  const analysis = useQuery({
    queryKey: ["deployment-analysis", deploymentId, attempt],
    queryFn: () => request<DeploymentAnalysis>(`/api/deployments/${deploymentId}/analysis`),
    staleTime: 60_000,
    retry: false,
  });

  return (
    <section className="rounded-card border border-line bg-card">
      <p className="border-b border-line px-5 py-3 text-[12px] font-medium uppercase tracking-[0.08em] text-ink-muted">
        KIO analysis
      </p>
      <div className="px-5 py-4">
        {analysis.isLoading ? (
          <p className="flex items-center gap-2 text-sm text-ink-muted" role="status">
            <Loader2 className="size-4 animate-spin" aria-hidden /> Analyzing the deployment failure…
          </p>
        ) : analysis.isError ? (
          <RetryableError message={analysis.error instanceof ApiError ? analysis.error.message : "Analysis temporarily unavailable."} onRetry={() => setAttempt((a) => a + 1)} />
        ) : analysis.data ? (
          <AnalysisBody data={analysis.data} onRetry={() => setAttempt((a) => a + 1)} />
        ) : null}
      </div>
    </section>
  );
}

function RetryableError({ message, onRetry }: { message: string; onRetry: () => void }) {
  return (
    <div className="space-y-3">
      <Notice tone="warning">{message}</Notice>
      <Button variant="secondary" size="sm" onClick={onRetry}>
        <RotateCcw className="size-3.5" aria-hidden /> Retry analysis
      </Button>
    </div>
  );
}

function AnalysisBody({ data, onRetry }: { data: DeploymentAnalysis; onRetry: () => void }) {
  if (data.status === "insufficient_evidence") {
    return (
      <div className="space-y-3">
        <p className="text-sm text-ink">
          Vercel did not provide enough information for KIO to diagnose this deployment.
        </p>
        <p className="text-[13px] text-ink-muted">Open the Vercel deployment logs for the full error.</p>
      </div>
    );
  }
  if (data.status === "failed") {
    return <RetryableError message={data.llm_error ?? "Analysis temporarily unavailable."} onRetry={onRetry} />;
  }

  return (
    <div className="space-y-4">
      <div className="flex flex-wrap items-center gap-2">
        {data.category ? <Badge tone="neutral">{data.category}</Badge> : null}
        {data.confidence ? (
          <Badge tone={CONFIDENCE_TONE[data.confidence] ?? "neutral"}>Confidence: {data.confidence}</Badge>
        ) : null}
      </div>
      {data.summary ? <p className="text-[14px] leading-6 text-ink">{data.summary}</p> : null}

      {data.likely_cause ? (
        <div>
          <p className="text-[11px] font-medium uppercase tracking-[0.06em] text-ink-muted">Likely cause</p>
          <p className="mt-1 text-[13.5px] leading-6 text-ink">{data.likely_cause}</p>
        </div>
      ) : null}

      {data.source_location ? (
        <div>
          <p className="text-[11px] font-medium uppercase tracking-[0.06em] text-ink-muted">Source location</p>
          <p className="mt-1 font-mono text-[13px] text-ink">
            {data.source_location.file}
            {data.source_location.line ? `:${data.source_location.line}` : ""}
            {data.source_location.column ? `:${data.source_location.column}` : ""}
          </p>
        </div>
      ) : (
        <p className="text-[12.5px] text-ink-muted">Source location unavailable.</p>
      )}

      {data.evidence.length > 0 ? (
        <div>
          <p className="text-[11px] font-medium uppercase tracking-[0.06em] text-ink-muted">Evidence</p>
          <ul className="mt-1.5 space-y-1">
            {data.evidence.map((line, i) => (
              <li key={i} className="flex gap-2 font-mono text-[12.5px] leading-5 text-ink-muted">
                <span aria-hidden>·</span>
                <span>{line}</span>
              </li>
            ))}
          </ul>
        </div>
      ) : null}

      {data.suggested_action ? (
        <div className="rounded-control border border-line bg-surface px-3.5 py-3">
          <p className="text-[11px] font-medium uppercase tracking-[0.06em] text-ink-muted">Suggested action</p>
          <p className="mt-1 text-[13.5px] leading-6 text-ink">{data.suggested_action}</p>
        </div>
      ) : null}

      {data.related_files.length > 0 ? (
        <div>
          <p className="text-[11px] font-medium uppercase tracking-[0.06em] text-ink-muted">Related files</p>
          <ul className="mt-1 space-y-0.5">
            {data.related_files.map((f) => (
              <li key={f} className="font-mono text-[12.5px] text-ink-muted">
                {f}
              </li>
            ))}
          </ul>
        </div>
      ) : null}

      <p className="flex items-center gap-1.5 text-[11px] text-ink-muted">
        <AlertTriangle className="size-3" aria-hidden />
        AI-generated diagnosis. Suggestion, not a verified fix.
      </p>
    </div>
  );
}
