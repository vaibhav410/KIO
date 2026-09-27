"use client";

import { useMutation, useQuery } from "@tanstack/react-query";
import { ExternalLink, RefreshCw, Rocket, Triangle, Unplug } from "lucide-react";
import Link from "next/link";
import { useRouter } from "next/navigation";
import { useState } from "react";

import {
  ACTION,
  Field,
  IntegrationCard,
  LinkButton,
  SELECT,
  statusOf,
} from "@/components/integrations/integration-card";
import { Button } from "@/components/ui/button";
import { Notice } from "@/components/ui/notice";
import { ApiError } from "@/lib/api";
import type { Connection, ConnectorResource, Deployment, VercelStatus } from "@/lib/types";
import { useApi } from "@/lib/use-api";
import { formatRelative } from "@/lib/utils";

const FLASH: Record<string, { tone: "success" | "danger" | "warning"; text: string }> = {
  connected: { tone: "success", text: "Vercel connected successfully. Choose the project KIO should follow." },
  access_denied: { tone: "warning", text: "Vercel connection was cancelled. Try again." },
  unauthorized: { tone: "danger", text: "The connection link expired or was already used. Start again." },
  validation_failed: { tone: "danger", text: "Vercel did not accept the authorization. Try again." },
  dependency_unavailable: { tone: "danger", text: "Vercel could not be reached. Try again in a moment." },
};

const message = (err: unknown, fallback: string) => (err instanceof ApiError ? err.message : fallback);

/** Vercel's deployment states, said plainly, with a dot colour a glance can read. */
function stateOf(d: Deployment | null): { label: string; dot: string } {
  switch (d?.state) {
    case "READY":
      return { label: "Ready", dot: "bg-success" };
    case "ERROR":
      return { label: "Failed", dot: "bg-sev-high" };
    case "CANCELED":
      return { label: "Canceled", dot: "bg-ink-muted" };
    case "BUILDING":
    case "INITIALIZING":
    case "QUEUED":
      return { label: "Building", dot: "bg-sev-medium" };
    default:
      return { label: d ? d.state.toLowerCase() : "No deployments yet", dot: "bg-ink-muted" };
  }
}

export function VercelConnectCard({
  connection,
  oauthAvailable,
  flash,
}: {
  connection: Connection | null;
  oauthAvailable: boolean;
  flash?: string | null;
}) {
  const { request } = useApi();
  const router = useRouter();
  const [notice, setNotice] = useState<{ tone: "success" | "danger" | "warning"; text: string } | null>(
    flash ? (FLASH[flash] ?? { tone: "danger", text: "Vercel connection failed. Try again." }) : null,
  );
  const status = statusOf(connection);
  const isOAuth = connection?.auth_method === "oauth";

  const connect = useMutation({
    mutationFn: () => request<{ authorize_url: string }>("/api/connections/vercel/authorize"),
    onSuccess: ({ authorize_url }) => window.location.assign(authorize_url),
    onError: (err) => setNotice({ tone: "danger", text: message(err, "Could not start the Vercel connection.") }),
  });

  const projects = useQuery({
    queryKey: ["vercel-projects"],
    queryFn: () => request<{ items: ConnectorResource[] }>("/api/connections/vercel/resources"),
    enabled: isOAuth && status !== "reauth",
    staleTime: 60_000,
    retry: false,
  });

  const deploy = useQuery({
    queryKey: ["vercel-status", connection?.selected_id],
    queryFn: () => request<VercelStatus>("/api/connections/vercel/status"),
    enabled: status === "connected",
    staleTime: 30_000,
    retry: false,
  });

  const select = useMutation({
    mutationFn: (id: string) =>
      request<Connection>("/api/connections/vercel/selection", { method: "PUT", body: { id } }),
    onSuccess: (c) => {
      setNotice({ tone: "success", text: `KIO now follows ${c.selected_name ?? "that project"}.` });
      router.refresh();
    },
    onError: (err) => setNotice({ tone: "danger", text: message(err, "Unable to access this Vercel project.") }),
  });

  const disconnect = useMutation({
    mutationFn: () => request<void>("/api/connections/vercel", { method: "DELETE" }),
    onSuccess: () => {
      setNotice(null);
      router.refresh();
    },
    onError: (err) => setNotice({ tone: "danger", text: message(err, "Could not disconnect Vercel.") }),
  });

  const busy = connect.isPending || select.isPending || disconnect.isPending;
  const production = deploy.data?.production ?? null;
  const latest = deploy.data?.latest ?? null;
  const prodState = stateOf(production);
  const connectLabel = connect.isPending ? "Connecting…" : status === "reauth" ? "Reconnect Vercel" : "Connect Vercel";

  const footer = !connection ? (
    oauthAvailable ? (
      <Button onClick={() => connect.mutate()} loading={connect.isPending} disabled={busy} className={ACTION}>
        {connectLabel}
      </Button>
    ) : null
  ) : (
    <>
      <Button
        variant="ghost"
        onClick={() => disconnect.mutate()}
        loading={disconnect.isPending}
        disabled={busy}
        className={ACTION}
      >
        <Unplug className="size-4" aria-hidden /> Disconnect
      </Button>
      {status === "reauth" && oauthAvailable ? (
        <Button onClick={() => connect.mutate()} loading={connect.isPending} disabled={busy} className={ACTION}>
          <RefreshCw className="size-4" aria-hidden /> {connectLabel}
        </Button>
      ) : null}
      {status === "connected" ? (
        <Link
          href="/deployments"
          className={`inline-flex items-center gap-2 rounded-control border border-line bg-card text-sm font-medium text-ink transition-colors hover:border-ink-muted/60 hover:bg-white/5 ${ACTION}`}
        >
          <Rocket className="size-4" aria-hidden /> Open deployments
        </Link>
      ) : null}
      {production?.url ? (
        <LinkButton href={production.url}>
          <ExternalLink className="size-4" aria-hidden /> View deployment
        </LinkButton>
      ) : null}
    </>
  );

  return (
    <IntegrationCard
      icon={<Triangle className="size-5" />}
      title="Vercel"
      description="Monitor deployment health in KIO. Read-only - KIO never deploys, rolls back or changes settings."
      status={status}
      footer={footer}
    >
      {notice ? <Notice tone={notice.tone}>{notice.text}</Notice> : null}

      {!connection ? (
        <>
          <p className="text-sm leading-6 text-ink-muted">
            Connect your Vercel account to see your project&apos;s production status and latest
            deployments next to KIO&apos;s reviews.
          </p>
          {!oauthAvailable ? (
            <Notice tone="warning">Vercel sign-in is not set up on this KIO server yet.</Notice>
          ) : null}
        </>
      ) : null}

      {connection && status === "reauth" ? (
        <Notice tone="warning" title="Vercel authorization expired">
          Reconnect Vercel to keep deployment status in KIO.
        </Notice>
      ) : null}

      {connection ? (
        <>
          {isOAuth ? <Field label="Account">{connection.account_name ?? "Vercel"}</Field> : null}

          <div>
            <label htmlFor="vercel-project" className="text-[12px] font-medium uppercase tracking-[0.08em] text-ink-muted">
              Project
            </label>
            <div className="mt-1.5">
              {!isOAuth ? (
                <p className="text-[15px] text-ink">{connection.selected_name ?? connection.target_label}</p>
              ) : projects.isLoading ? (
                <p className="text-sm text-ink-muted" role="status">
                  Loading projects…
                </p>
              ) : projects.isError ? (
                <Notice tone="danger">{message(projects.error, "Unable to load Vercel projects.")}</Notice>
              ) : (
                <select
                  id="vercel-project"
                  className={SELECT}
                  value={connection.selected_id ?? ""}
                  disabled={status === "reauth" || busy}
                  onChange={(e) => e.target.value && select.mutate(e.target.value)}
                >
                  <option value="" disabled>
                    Select a project
                  </option>
                  {(projects.data?.items ?? []).map((p) => (
                    <option key={p.id} value={p.id}>
                      {p.name}
                    </option>
                  ))}
                </select>
              )}
            </div>
          </div>

          {status === "connected" ? (
            deploy.isLoading ? (
              <p className="text-sm text-ink-muted" role="status">
                Loading deployment status…
              </p>
            ) : deploy.isError ? (
              <Notice tone="warning">{message(deploy.error, "Unable to load deployment status.")}</Notice>
            ) : (
              <div className="grid gap-5 sm:grid-cols-2">
                <Field label="Production">
                  <span className="inline-flex items-center gap-2">
                    <span aria-hidden className={`size-2 rounded-full ${prodState.dot}`} />
                    {prodState.label}
                  </span>
                </Field>
                <Field label="Latest deployment">
                  {latest ? (
                    <span title={latest.commit_message ?? undefined}>{formatRelative(latest.created_at)}</span>
                  ) : (
                    <span className="text-ink-muted">None yet</span>
                  )}
                </Field>
              </div>
            )
          ) : null}
        </>
      ) : null}
    </IntegrationCard>
  );
}
