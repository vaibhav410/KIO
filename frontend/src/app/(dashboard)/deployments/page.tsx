import Link from "next/link";

import { PageHeader } from "@/components/layout/app-shell";
import { DeploymentsPanel } from "@/components/deployments/deployments-panel";
import { EmptyState } from "@/components/ui/empty-state";
import { Notice } from "@/components/ui/notice";
import { ApiError } from "@/lib/api";
import { serverApi } from "@/lib/api-server";
import type { Connection, ConnectionsResponse, DeploymentsResponse } from "@/lib/types";

export const metadata = { title: "Deployments" };
export const dynamic = "force-dynamic";

export default async function DeploymentsPage() {
  let vercel: Connection | null = null;
  let initial: DeploymentsResponse = { items: [] };
  let loadError: string | null = null;
  try {
    const conns = await serverApi<ConnectionsResponse>("/api/connections");
    vercel = conns.connections.find((c) => c.provider === "vercel" && c.status === "active") ?? null;
    if (vercel) {
      initial = await serverApi<DeploymentsResponse>("/api/deployments");
    }
  } catch (err) {
    loadError = err instanceof ApiError ? err.message : "Unexpected error.";
  }

  return (
    <div className="space-y-6">
      <PageHeader
        title="Deployments"
        description="Vercel deployments for your connected project, with KIO's evidence-based diagnosis of anything that failed."
      />
      {loadError ? <Notice tone="danger">{loadError}</Notice> : null}
      {!vercel && !loadError ? (
        <EmptyState
          title="Connect Vercel to see deployments"
          description="KIO reads deployment status, build logs and errors - never deploys, redeploys or changes settings."
          action={
            <Link href="/settings/integrations" className="text-sm font-medium text-primary hover:underline">
              Go to Integrations →
            </Link>
          }
        />
      ) : null}
      {vercel ? <DeploymentsPanel initial={initial.items} /> : null}
    </div>
  );
}
