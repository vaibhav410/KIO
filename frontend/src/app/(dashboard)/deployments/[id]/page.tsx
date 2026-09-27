import Link from "next/link";

import { PageHeader } from "@/components/layout/app-shell";
import { DeploymentDetail } from "@/components/deployments/deployment-detail";
import { Notice } from "@/components/ui/notice";
import { ApiError } from "@/lib/api";
import { serverApi } from "@/lib/api-server";
import type { Deployment } from "@/lib/types";

export const dynamic = "force-dynamic";

export default async function DeploymentPage({ params }: { params: Promise<{ id: string }> }) {
  const { id } = await params;
  let deployment: Deployment;
  try {
    deployment = await serverApi<Deployment>(`/api/deployments/${id}`);
  } catch (err) {
    const e = err instanceof ApiError ? err : null;
    return (
      <>
        <PageHeader title="Deployment" />
        <Notice tone={e?.status === 404 ? "warning" : "danger"} title={e?.status === 404 ? "Deployment not found" : "Could not load deployment"}>
          {e?.message}
          <div className="mt-2">
            <Link href="/deployments" className="text-primary hover:underline">
              Back to deployments
            </Link>
          </div>
        </Notice>
      </>
    );
  }

  return (
    <div className="space-y-4">
      <PageHeader
        title={deployment.commit_message || deployment.commit_ref || deployment.id.slice(0, 12)}
        description={
          <Link href="/deployments" className="text-primary hover:underline">
            ← Deployments
          </Link>
        }
      />
      <DeploymentDetail initial={deployment} />
    </div>
  );
}
