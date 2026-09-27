"use client";

import { useMutation } from "@tanstack/react-query";
import { Triangle, Unplug } from "lucide-react";
import { useRouter } from "next/navigation";
import { useState } from "react";

import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import { Card, CardBody, CardHeader } from "@/components/ui/card";
import { Notice } from "@/components/ui/notice";
import { ApiError } from "@/lib/api";
import type { Connection } from "@/lib/types";
import { useApi } from "@/lib/use-api";
import { formatRelative } from "@/lib/utils";

const INPUT =
  "w-full rounded-control border border-line bg-surface px-3 py-2 font-mono text-[13px] outline-none placeholder:text-ink-muted focus:border-accent";

export function VercelConnectCard({ connection }: { connection: Connection | null }) {
  const { request } = useApi();
  const router = useRouter();
  const [token, setToken] = useState("");
  const [project, setProject] = useState("");
  const [error, setError] = useState<string | null>(null);

  const connect = useMutation({
    mutationFn: () =>
      request<Connection>("/api/connections/vercel", {
        method: "PUT",
        body: { token: token.trim(), project: project.trim() },
      }),
    onSuccess: () => {
      setToken("");
      setError(null);
      router.refresh();
    },
    onError: (err) => setError(err instanceof ApiError ? err.message : "Could not connect Vercel."),
  });

  const disconnect = useMutation({
    mutationFn: () => request<void>("/api/connections/vercel", { method: "DELETE" }),
    onSuccess: () => {
      setError(null);
      router.refresh();
    },
    onError: (err) => setError(err instanceof ApiError ? err.message : "Could not disconnect."),
  });

  const busy = connect.isPending || disconnect.isPending;

  return (
    <Card>
      <CardHeader
        title={
          <span className="flex items-center gap-2">
            <Triangle className="size-4" aria-hidden /> Vercel
          </span>
        }
        description="Deploy status in your weekly report. Read-only - KIO never deploys or rolls back."
        action={
          connection ? <Badge tone="success">Connected</Badge> : <Badge tone="neutral">Not connected</Badge>
        }
      />
      <CardBody className="space-y-4">
        {error ? <Notice tone="danger">{error}</Notice> : null}

        {connection ? (
          <>
            <dl className="space-y-1 text-sm">
              <div className="flex gap-2">
                <dt className="text-ink-muted">Following</dt>
                <dd className="font-medium">{connection.target_label ?? "Vercel"}</dd>
              </div>
              <div className="flex gap-2">
                <dt className="text-ink-muted">Last read</dt>
                <dd>
                  {connection.last_used_at ? formatRelative(connection.last_used_at) : "not yet"}
                  {connection.last_status === "failed" ? " · failed" : ""}
                </dd>
              </div>
            </dl>
            {connection.last_status === "failed" && connection.last_error ? (
              <Notice tone="warning" title="Vercel refused the last read">
                {connection.last_error}
              </Notice>
            ) : null}
            <p className="text-[12px] leading-5 text-ink-muted">
              Deployments are read when a weekly report is generated, for that week only.
            </p>
            <Button
              variant="ghost"
              onClick={() => disconnect.mutate()}
              loading={disconnect.isPending}
              disabled={busy}
            >
              <Unplug className="size-3.5" aria-hidden /> Disconnect
            </Button>
          </>
        ) : (
          <form
            className="space-y-3"
            onSubmit={(e) => {
              e.preventDefault();
              connect.mutate();
            }}
          >
            <label className="block space-y-1">
              <span className="text-sm text-ink-muted">Access token</span>
              <input
                value={token}
                onChange={(e) => setToken(e.target.value)}
                placeholder="vercel.com/account/tokens"
                className={INPUT}
                autoComplete="off"
                spellCheck={false}
              />
            </label>
            <label className="block space-y-1">
              <span className="text-sm text-ink-muted">Project</span>
              <input
                value={project}
                onChange={(e) => setProject(e.target.value)}
                placeholder="my-app"
                className={INPUT}
                autoComplete="off"
                spellCheck={false}
              />
              <span className="block text-[12px] leading-5 text-ink-muted">
                The project name as it appears in Vercel. KIO stores its id, so renaming the
                project later will not break this.
              </span>
            </label>
            <Button type="submit" loading={connect.isPending} disabled={busy}>
              Connect Vercel
            </Button>
            <p className="text-[12px] leading-5 text-ink-muted">
              The token is checked with Vercel before saving, then stored encrypted. KIO only
              ever reads deployments.
            </p>
          </form>
        )}
      </CardBody>
    </Card>
  );
}
