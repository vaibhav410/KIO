"use client";

import { useMutation, useQuery } from "@tanstack/react-query";
import { CalendarClock, Download, Loader2, Plus, Trash2 } from "lucide-react";
import { useEffect, useState } from "react";

import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import { Markdown } from "@/components/ui/markdown";
import { Notice } from "@/components/ui/notice";
import { ApiError } from "@/lib/api";
import { downloadExport } from "@/lib/download";
import type { Job, Repository, ReportList, ScheduleList, WeeklyReport } from "@/lib/types";
import { useApi } from "@/lib/use-api";
import { formatRelative } from "@/lib/utils";

const DAYS = ["Monday", "Tuesday", "Wednesday", "Thursday", "Friday", "Saturday", "Sunday"];

function localTimeHint(hourUtc: number, minuteUtc: number): string {
  const d = new Date(Date.UTC(2026, 0, 5, hourUtc, minuteUtc));
  return d.toLocaleTimeString(undefined, { hour: "2-digit", minute: "2-digit" });
}

/**
 * Weekly engineering reports: counted from KIO's own records plus GitHub activity, on demand or
 * on a schedule the Redis-backed scheduler fires (FR-E2/E4).
 */
export function ReportsPanel({
  repos,
  initialReports,
  initialSchedules,
}: {
  repos: Repository[];
  initialReports: WeeklyReport[];
  initialSchedules: ScheduleList;
}) {
  const { request } = useApi();
  const [scope, setScope] = useState<string>("");
  const [selectedId, setSelectedId] = useState<string | null>(initialReports[0]?.id ?? null);
  const [jobId, setJobId] = useState<string | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [mounted, setMounted] = useState(false);
  useEffect(() => setMounted(true), []);

  const reports = useQuery({
    queryKey: ["reports"],
    queryFn: () => request<ReportList>("/api/reports/weekly"),
    initialData: { items: initialReports },
    staleTime: 15_000,
  });
  const items = reports.data?.items ?? [];
  const summary = items.find((r) => r.id === selectedId) ?? items[0];

  const detail = useQuery({
    queryKey: ["report", summary?.id],
    queryFn: () => request<WeeklyReport>(`/api/reports/${summary?.id}`),
    enabled: Boolean(summary?.id),
  });
  const report = detail.data ?? summary;

  const schedules = useQuery({
    queryKey: ["schedules"],
    queryFn: () => request<ScheduleList>("/api/reports/schedules"),
    initialData: initialSchedules,
    staleTime: 30_000,
  });

  const generate = useMutation({
    mutationFn: () =>
      request<Job>("/api/reports/weekly", { method: "POST", body: scope ? { repo_id: scope } : {} }),
    onMutate: () => setError(null),
    onSuccess: (job) => {
      if (job.status === "failed") setError(job.error ?? "Report failed");
      else if (job.status === "done") {
        setSelectedId((job.result?.report_id as string) ?? null);
        reports.refetch();
      } else setJobId(job.id);
    },
    onError: (e) => setError(e instanceof ApiError ? e.message : "Could not start the report."),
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
      setSelectedId((j.result?.report_id as string) ?? null);
      setJobId(null);
      reports.refetch();
    } else if (j.status === "failed") {
      setError(j.error ?? "Report failed");
      setJobId(null);
    }
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [job.data]);

  const [day, setDay] = useState(0);
  const [hour, setHour] = useState(7);
  const addSchedule = useMutation({
    mutationFn: () =>
      request<unknown>("/api/reports/schedules", {
        method: "POST",
        body: { repo_id: scope || null, day_of_week: day, hour_utc: hour, minute_utc: 0 },
      }),
    onSuccess: () => schedules.refetch(),
    onError: (e) => setError(e instanceof ApiError ? e.message : "Could not create the schedule."),
  });
  const toggleSchedule = useMutation({
    mutationFn: ({ id, enabled }: { id: string; enabled: boolean }) =>
      request<unknown>(`/api/reports/schedules/${id}`, { method: "PATCH", body: { enabled } }),
    onSuccess: () => schedules.refetch(),
  });
  const removeSchedule = useMutation({
    mutationFn: (id: string) => request<void>(`/api/reports/schedules/${id}`, { method: "DELETE" }),
    onSuccess: () => schedules.refetch(),
  });

  const busy = generate.isPending || Boolean(jobId);
  const repoName = new Map(repos.map((r) => [r.id, r.full_name]));

  return (
    <div className="space-y-4">
      <section className="rounded-card border border-line bg-card">
        <div className="flex flex-wrap items-center gap-3 border-b border-line px-5 py-4">
          <div className="min-w-0 flex-1">
            <h2 className="text-[15px] font-semibold text-ink">This week</h2>
            <p className="text-[13px] text-ink-muted">
              Reviews, findings, fixes and verification runs counted from KIO&apos;s records, plus pull requests and issues read from GitHub. Numbers are counted, never estimated.
            </p>
          </div>
          <select
            value={scope}
            onChange={(e) => setScope(e.target.value)}
            aria-label="Scope"
            className="h-8 w-full min-w-0 max-w-full rounded-control border border-line bg-surface px-2 font-mono text-[13px] text-ink sm:w-auto sm:max-w-[18rem]"
          >
            <option value="">All repositories</option>
            {repos.map((r) => (
              <option key={r.id} value={r.id}>{r.full_name}</option>
            ))}
          </select>
          <Button loading={busy} disabled={busy} onClick={() => generate.mutate()}>
            Generate report
          </Button>
        </div>
        {busy ? (
          <p className="flex items-center gap-2 px-5 py-3 font-mono text-[11px] text-ink-muted">
            <Loader2 className="size-3 animate-spin" aria-hidden /> {job.data?.message ?? "queued"}
          </p>
        ) : null}
        {error ? <div className="px-5 py-3"><Notice tone="danger">{error}</Notice></div> : null}
      </section>

      <section className="rounded-card border border-line bg-card">
        <div className="flex flex-wrap items-center gap-2 border-b border-line px-5 py-3">
          <CalendarClock className="size-4 text-ink-muted" aria-hidden />
          <p className="text-[13px] font-semibold text-ink">Scheduled delivery</p>
          <Badge tone={schedules.data?.scheduler === "running" ? "success" : "neutral"}>
            scheduler {schedules.data?.scheduler ?? "unknown"}
          </Badge>
          <span className="font-mono text-[11px] text-ink-muted">
            checks every {schedules.data?.tick_seconds ?? 60}s
          </span>
        </div>
        <div className="space-y-3 px-5 py-4">
          <div className="flex flex-wrap items-end gap-2">
            <label className="text-[12px] text-ink-muted">
              Day
              <select
                value={day}
                onChange={(e) => setDay(Number(e.target.value))}
                className="ml-2 h-8 rounded-control border border-line bg-surface px-2 text-[13px] text-ink"
              >
                {DAYS.map((d, i) => (
                  <option key={d} value={i}>{d}</option>
                ))}
              </select>
            </label>
            <label className="text-[12px] text-ink-muted">
              Hour (UTC)
              <input
                type="number"
                min={0}
                max={23}
                value={hour}
                onChange={(e) => setHour(Math.min(23, Math.max(0, Number(e.target.value) || 0)))}
                className="ml-2 h-8 w-16 rounded-control border border-line bg-surface px-2 font-mono text-[13px] text-ink"
              />
            </label>
            <span className="text-[12px] text-ink-muted" suppressHydrationWarning>
              {mounted ? `= ${localTimeHint(hour, 0)} your time` : ""}
            </span>
            <Button size="sm" variant="secondary" loading={addSchedule.isPending} onClick={() => addSchedule.mutate()}>
              <Plus className="size-3.5" aria-hidden /> Add schedule
            </Button>
          </div>
          {(schedules.data?.items ?? []).length === 0 ? (
            <p className="text-[12px] text-ink-muted">No schedule yet. Reports are generated only when you click Generate.</p>
          ) : (
            <ul className="divide-y divide-line rounded-control border border-line">
              {(schedules.data?.items ?? []).map((s) => (
                <li key={s.id} className="flex flex-wrap items-center gap-3 px-3 py-2">
                  <span className="text-[13px] text-ink">
                    {DAYS[s.day_of_week]} {String(s.hour_utc).padStart(2, "0")}:{String(s.minute_utc).padStart(2, "0")} UTC
                  </span>
                  <span className="font-mono text-[11px] text-ink-muted">
                    {s.repo_id ? (repoName.get(s.repo_id) ?? "one repository") : "all repositories"} · next {formatRelative(s.next_run_at)}
                    {s.runs_total ? ` · ${s.runs_total} run(s), ${s.runs_failed} failed` : ""}
                  </span>
                  {s.last_status ? <Badge tone={s.last_status === "done" ? "success" : "danger"}>{s.last_status}</Badge> : null}
                  <span className="ml-auto flex gap-2">
                    <Button size="sm" variant="ghost" onClick={() => toggleSchedule.mutate({ id: s.id, enabled: !s.enabled })}>
                      {s.enabled ? "Pause" : "Resume"}
                    </Button>
                    <Button size="sm" variant="ghost" onClick={() => removeSchedule.mutate(s.id)}>
                      <Trash2 className="size-3.5" aria-hidden />
                    </Button>
                  </span>
                </li>
              ))}
            </ul>
          )}
        </div>
      </section>

      <div className="grid gap-4 lg:grid-cols-[280px_minmax(0,1fr)]">
        <aside className="overflow-hidden rounded-card border border-line bg-card">
          <p className="eyebrow border-b border-line px-4 py-3 text-ink-muted">Reports · {items.length}</p>
          {items.length === 0 ? (
            <p className="px-4 py-8 text-center text-sm text-ink-muted">No reports yet.</p>
          ) : (
            <ul className="max-h-[520px] divide-y divide-line overflow-auto">
              {items.map((r) => (
                <li key={r.id}>
                  <button
                    type="button"
                    onClick={() => setSelectedId(r.id)}
                    className={`flex w-full flex-col gap-0.5 px-4 py-3 text-left hover:bg-white/5 ${report?.id === r.id ? "bg-white/8" : ""}`}
                  >
                    <span className="text-[13px] font-medium text-ink">
                      Week to {r.period_end.slice(0, 10)}
                    </span>
                    <span className="truncate font-mono text-[11px] text-ink-muted">
                      {r.repo_id ? (repoName.get(r.repo_id) ?? "one repository") : "all repositories"} · {r.source}
                    </span>
                  </button>
                </li>
              ))}
            </ul>
          )}
        </aside>

        <section className="min-w-0 rounded-card border border-line bg-card">
          {!report ? (
            <p className="px-5 py-10 text-center text-sm text-ink-muted">Generate a report to see the week.</p>
          ) : (
            <>
              <div className="flex flex-wrap items-center gap-2 border-b border-line px-5 py-3">
                <span className="text-[14px] font-semibold text-ink">
                  Week to {report.period_end.slice(0, 10)}
                </span>
                <Badge tone={report.source === "scheduled" ? "primary" : "neutral"}>{report.source}</Badge>
                <span className="font-mono text-[11px] text-ink-muted">{report.model}</span>
                <span className="ml-auto flex gap-2">
                  {(["md", "html", "pdf"] as const).map((fmt) => (
                    <Button
                      key={fmt}
                      size="sm"
                      variant="secondary"
                      onClick={() =>
                        downloadExport(request, `/api/reports/${report.id}/export?format=${fmt}`, `kio-weekly-report.${fmt}`).catch((e) =>
                          setError(e instanceof ApiError ? e.message : "Export failed."),
                        )
                      }
                    >
                      <Download className="size-3.5" aria-hidden /> {fmt.toUpperCase()}
                    </Button>
                  ))}
                </span>
              </div>
              {report.github_error ? (
                <div className="px-5 pt-3">
                  <Notice tone="warning" title="GitHub data was unavailable for this run">
                    {report.github_error}. KIO&apos;s own counts are unaffected.
                  </Notice>
                </div>
              ) : null}
              <div className="max-h-[640px] overflow-auto px-5 py-4">
                <Markdown source={report.content_md} />
              </div>
            </>
          )}
        </section>
      </div>
    </div>
  );
}
