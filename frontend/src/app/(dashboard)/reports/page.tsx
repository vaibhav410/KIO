import Link from "next/link";

import { PageHeader } from "@/components/layout/app-shell";
import { ReportsPanel } from "@/components/reports/reports-panel";
import { EmptyState } from "@/components/ui/empty-state";
import { Notice } from "@/components/ui/notice";
import { ApiError } from "@/lib/api";
import { serverApi } from "@/lib/api-server";
import type { Me, ReportList, Repository, ScheduleList } from "@/lib/types";

export const metadata = { title: "Weekly reports" };
export const dynamic = "force-dynamic";

export default async function ReportsPage() {
  let me: Me;
  let repos: Repository[] = [];
  let reports: ReportList = { items: [] };
  let schedules: ScheduleList = { items: [], scheduler: "unknown", tick_seconds: 60 };
  try {
    me = await serverApi<Me>("/api/me");
    if (me.github) {
      [repos, reports, schedules] = await Promise.all([
        serverApi<Repository[]>("/api/repos"),
        serverApi<ReportList>("/api/reports/weekly"),
        serverApi<ScheduleList>("/api/reports/schedules"),
      ]);
    }
  } catch (err) {
    return (
      <>
        <PageHeader title="Weekly reports" />
        <Notice tone="danger" title="Could not load reports">
          {err instanceof ApiError ? err.message : "Unexpected error."}
        </Notice>
      </>
    );
  }

  return (
    <div className="space-y-6">
      <PageHeader
        title="Weekly reports"
        description="What actually happened this week: reviews, findings, fixes and verification runs counted from KIO's records, plus pull-request and issue activity from GitHub."
      />
      {!me.github ? (
        <EmptyState
          title="Connect GitHub to build weekly reports"
          description="Reports combine KIO's own activity with pull requests and issues read from your repositories."
          action={
            <Link href="/settings/integrations" className="text-sm font-medium text-primary hover:underline">
              Go to Integrations →
            </Link>
          }
        />
      ) : (
        <ReportsPanel repos={repos} initialReports={reports.items} initialSchedules={schedules} />
      )}
    </div>
  );
}
