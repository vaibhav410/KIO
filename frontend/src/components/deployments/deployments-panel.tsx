"use client";

import { useQuery } from "@tanstack/react-query";
import { CheckCircle2, CircleDashed, ExternalLink, Loader2, Search, XCircle } from "lucide-react";
import Link from "next/link";
import { useMemo, useState } from "react";

import { Badge } from "@/components/ui/badge";
import { Notice } from "@/components/ui/notice";
import { ApiError } from "@/lib/api";
import type { Deployment, DeploymentsResponse } from "@/lib/types";
import { useApi } from "@/lib/use-api";
import { formatRelative } from "@/lib/utils";

type StatusFilter = "all" | "READY" | "BUILDING" | "ERROR" | "CANCELED";
type EnvFilter = "all" | "production" | "preview";

const STATUS_TABS: { key: StatusFilter; label: string }[] = [
  { key: "all", label: "All" },
  { key: "READY", label: "Ready" },
  { key: "BUILDING", label: "Building" },
  { key: "ERROR", label: "Failed" },
  { key: "CANCELED", label: "Canceled" },
];

const BUILDING_STATES = new Set(["BUILDING", "QUEUED", "INITIALIZING"]);
const FAILED_STATES = new Set(["ERROR", "CANCELED", "BLOCKED"]);

function statusMeta(state: string): { icon: typeof CheckCircle2; tone: "success" | "warning" | "danger" | "neutral"; label: string } {
  if (state === "READY") return { icon: CheckCircle2, tone: "success", label: "Ready" };
  if (BUILDING_STATES.has(state)) return { icon: Loader2, tone: "warning", label: "Building" };
  if (FAILED_STATES.has(state)) return { icon: XCircle, tone: "danger", label: state === "CANCELED" ? "Canceled" : "Failed" };
  return { icon: CircleDashed, tone: "neutral", label: state };
}

export function DeploymentsPanel({ initial }: { initial: Deployment[] }) {
  const { request } = useApi();
  const [status, setStatus] = useState<StatusFilter>("all");
  const [env, setEnv] = useState<EnvFilter>("all");
  const [search, setSearch] = useState("");

  const anyBuilding = initial.some((d) => BUILDING_STATES.has(d.state));
  const list = useQuery({
    queryKey: ["deployments"],
    queryFn: () => request<DeploymentsResponse>("/api/deployments"),
    initialData: { items: initial },
    staleTime: 15_000,
    // A deployment mid-build is the one state genuinely worth polling for; everything else
    // (Ready, Failed) is final, so polling stops once nothing is building any more (spec §13:
    // "do not create aggressive polling").
    refetchInterval: anyBuilding ? 20_000 : false,
  });

  const filtered = useMemo(() => {
    const items = list.data?.items ?? [];
    const needle = search.trim().toLowerCase();
    return items.filter((d) => {
      if (status !== "all" && d.state !== status) return false;
      if (env !== "all" && d.environment !== env) return false;
      if (!needle) return true;
      return (
        d.id.toLowerCase().includes(needle) ||
        (d.commit_sha ?? "").toLowerCase().includes(needle) ||
        (d.commit_ref ?? "").toLowerCase().includes(needle) ||
        d.project.toLowerCase().includes(needle)
      );
    });
  }, [list.data, status, env, search]);

  return (
    <div className="space-y-4">
      {list.isError ? (
        <Notice tone="danger">{list.error instanceof ApiError ? list.error.message : "Could not load deployments."}</Notice>
      ) : null}

      <div className="flex flex-col gap-3 sm:flex-row sm:items-center sm:justify-between">
        <div className="flex flex-wrap gap-1.5" role="group" aria-label="Filter by status">
          {STATUS_TABS.map((tab) => (
            <button
              key={tab.key}
              type="button"
              onClick={() => setStatus(tab.key)}
              aria-pressed={status === tab.key}
              className={`h-8 rounded-control border px-3 text-[13px] transition-colors ${
                status === tab.key ? "border-accent bg-accent-soft text-ink" : "border-line text-ink-muted hover:text-ink"
              }`}
            >
              {tab.label}
            </button>
          ))}
        </div>
        <div className="flex gap-2">
          <select
            aria-label="Environment"
            value={env}
            onChange={(e) => setEnv(e.target.value as EnvFilter)}
            className="h-8 rounded-control border border-line bg-surface px-2 text-[13px] text-ink"
          >
            <option value="all">All environments</option>
            <option value="production">Production</option>
            <option value="preview">Preview</option>
          </select>
          <div className="relative">
            <Search className="pointer-events-none absolute left-2.5 top-1/2 size-3.5 -translate-y-1/2 text-ink-muted" aria-hidden />
            <input
              value={search}
              onChange={(e) => setSearch(e.target.value)}
              placeholder="Search commit, branch…"
              aria-label="Search deployments"
              className="h-8 w-full rounded-control border border-line bg-surface pl-8 pr-3 text-[13px] outline-none placeholder:text-ink-muted focus:border-accent sm:w-52"
            />
          </div>
        </div>
      </div>

      {filtered.length === 0 ? (
        <p className="rounded-card border border-dashed border-line bg-card px-6 py-10 text-center text-sm text-ink-muted">
          No deployments match these filters.
        </p>
      ) : (
        <ul className="divide-y divide-line overflow-hidden rounded-card border border-line bg-card">
          {filtered.map((d) => {
            const meta = statusMeta(d.state);
            const Icon = meta.icon;
            return (
              <li key={d.id}>
                <Link href={`/deployments/${d.id}`} className="flex items-center gap-3 px-4 py-3 transition-colors hover:bg-white/5">
                  <Icon className={`size-4 shrink-0 ${meta.tone === "success" ? "text-success" : meta.tone === "danger" ? "text-sev-high" : meta.tone === "warning" ? "text-sev-medium animate-spin" : "text-ink-muted"}`} aria-hidden />
                  <div className="min-w-0 flex-1">
                    <div className="flex items-center gap-2">
                      <span className="truncate text-[13.5px] font-medium text-ink">
                        {d.commit_message || d.commit_ref || d.id.slice(0, 12)}
                      </span>
                      <Badge tone={d.environment === "production" ? "primary" : "neutral"}>{d.environment}</Badge>
                    </div>
                    <p className="mt-0.5 truncate font-mono text-[12px] text-ink-muted">
                      {d.commit_ref ?? "—"} · {d.commit_sha ? d.commit_sha.slice(0, 7) : "no commit"}
                    </p>
                  </div>
                  <span className="shrink-0 text-[12px] text-ink-muted">{formatRelative(d.created_at)}</span>
                  {d.url ? (
                    <ExternalLink className="size-3.5 shrink-0 text-ink-muted" aria-hidden />
                  ) : null}
                </Link>
              </li>
            );
          })}
        </ul>
      )}
    </div>
  );
}
