"use client";

import { useQuery } from "@tanstack/react-query";
import { CheckCircle2, CircleDashed, ExternalLink, XCircle } from "lucide-react";
import Link from "next/link";
import type { ReactNode } from "react";

import type { DeploymentMatch } from "@/lib/types";
import { useApi } from "@/lib/use-api";

/**
 * KIO's review next to what Vercel built from the same commit (ADR-0015).
 *
 * A deployment is only ever shown here when its commit SHA equals the pull request's head
 * SHA - the backend checks that equality itself. No branch-name matching, no guessing by
 * time. With Vercel not connected, or no deployment for this exact commit, the block says so
 * quietly or not at all; the rest of the page never depends on it.
 */
export function DeploymentChecks({
  headSha,
  reviewId,
  reviewStatus,
}: {
  headSha: string | null;
  reviewId: string | null;
  reviewStatus: string | null;
}) {
  const { request } = useApi();
  const match = useQuery({
    queryKey: ["deployment-for-commit", headSha],
    queryFn: () => request<DeploymentMatch>(`/api/connections/vercel/deployment?sha=${headSha}`),
    enabled: Boolean(headSha),
    staleTime: 30_000,
    retry: false,
  });

  if (!headSha || !match.data?.connected) return null;
  const d = match.data.deployment;

  return (
    <section
      aria-label="Checks for this commit"
      className="rounded-card border border-line bg-card px-5 py-4"
    >
      <div className="flex flex-col gap-4 sm:flex-row sm:items-center sm:justify-between">
        <ul className="grid gap-x-8 gap-y-2 text-sm sm:grid-cols-3">
          {reviewStatus ? (
            <Row
              icon={reviewIcon(reviewStatus)}
              label="KIO review"
              value={
                reviewId ? (
                  <Link href={`/reviews/${reviewId}`} className="underline-offset-4 hover:underline">
                    {reviewStatus}
                  </Link>
                ) : (
                  reviewStatus
                )
              }
            />
          ) : null}
          {d ? (
            <>
              <Row icon={buildIcon(d.state)} label="Vercel build" value={buildLabel(d.state)} />
              <Row
                icon={buildIcon(d.state)}
                label="Deployment"
                value={
                  d.state === "READY"
                    ? d.environment === "production"
                      ? "Production ready"
                      : "Preview ready"
                    : buildLabel(d.state)
                }
              />
            </>
          ) : (
            <li className="text-ink-muted sm:col-span-2">
              No Vercel deployment found for commit {headSha.slice(0, 7)} yet.
            </li>
          )}
        </ul>
        <div className="flex shrink-0 gap-2">
          {d && (d.state === "ERROR" || d.state === "CANCELED" || d.state === "BLOCKED") ? (
            <Link
              href={`/deployments/${d.id}`}
              className="inline-flex h-9 items-center justify-center gap-2 rounded-control bg-primary px-4 text-sm font-medium text-ink-inverse transition-colors hover:bg-primary-strong"
            >
              View analysis
            </Link>
          ) : null}
          {d?.url && d.state === "READY" ? (
            <a
              href={d.url}
              target="_blank"
              rel="noreferrer"
              className="inline-flex h-9 items-center justify-center gap-2 rounded-control border border-line px-4 text-sm font-medium text-ink transition-colors hover:border-ink-muted/60 hover:bg-white/5"
            >
              <ExternalLink className="size-4" aria-hidden /> View deployment
            </a>
          ) : null}
        </div>
      </div>
    </section>
  );
}

function Row({ icon, label, value }: { icon: ReactNode; label: string; value: ReactNode }) {
  return (
    <li className="flex items-center gap-2">
      {icon}
      <span className="text-ink-muted">{label}</span>
      <span className="font-medium text-ink">{value}</span>
    </li>
  );
}

function buildLabel(state: string): string {
  if (state === "READY") return "Passed";
  if (state === "ERROR") return "Failed";
  if (state === "CANCELED") return "Canceled";
  return "Building";
}

function buildIcon(state: string): ReactNode {
  if (state === "READY") return <CheckCircle2 className="size-4 text-success" aria-hidden />;
  if (state === "ERROR") return <XCircle className="size-4 text-sev-high" aria-hidden />;
  return <CircleDashed className="size-4 text-ink-muted" aria-hidden />;
}

/** Only an approved or posted review earns a tick; a draft is not a pass. */
function reviewIcon(status: string): ReactNode {
  if (status === "approved" || status === "posted") {
    return <CheckCircle2 className="size-4 text-success" aria-hidden />;
  }
  if (status === "rejected") return <XCircle className="size-4 text-ink-muted" aria-hidden />;
  return <CircleDashed className="size-4 text-ink-muted" aria-hidden />;
}
