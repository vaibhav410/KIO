"use client";

import { useMutation } from "@tanstack/react-query";
import { Github, Unplug } from "lucide-react";
import Image from "next/image";
import { useRouter } from "next/navigation";
import { useState } from "react";

import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import { Card, CardBody, CardHeader } from "@/components/ui/card";
import { Notice } from "@/components/ui/notice";
import { ApiError } from "@/lib/api";
import type { GitHubConnection } from "@/lib/types";
import { useApi } from "@/lib/use-api";
import { formatRelative } from "@/lib/utils";

export function GitHubConnectCard({ connection }: { connection: GitHubConnection | null }) {
  const { request } = useApi();
  const router = useRouter();
  const [error, setError] = useState<string | null>(null);
  /** Set when the backend refuses because this host cannot complete GitHub's callback. */
  const [connectFrom, setConnectFrom] = useState<string | null>(null);

  const connect = useMutation({
    mutationFn: () => request<{ authorize_url: string }>("/api/auth/github"),
    onSuccess: ({ authorize_url }) => window.location.assign(authorize_url),
    onError: (err) => {
      const api = err instanceof ApiError ? err : null;
      setError(api?.message ?? "Could not start GitHub connection.");
      const from = api?.details?.["connect_from"];
      setConnectFrom(typeof from === "string" ? from : null);
    },
  });

  const disconnect = useMutation({
    mutationFn: () => request<void>("/api/auth/github", { method: "DELETE" }),
    onSuccess: () => router.refresh(),
    onError: (err) => setError(err instanceof ApiError ? err.message : "Could not disconnect GitHub."),
  });

  return (
    <Card>
      <CardHeader
        title={
          <span className="flex items-center gap-2">
            <Github className="size-4" aria-hidden /> GitHub
          </span>
        }
        description="Repository access for analysis and PR review. Scopes: repo, read:user, read:org."
        action={
          connection ? <Badge tone="success">Connected</Badge> : <Badge tone="neutral">Not connected</Badge>
        }
      />
      <CardBody className="space-y-4">
        {error ? (
          <Notice tone={connectFrom ? "warning" : "danger"} title={connectFrom ? "Connect from your computer" : undefined}>
            {error}
            {connectFrom ? (
              <p className="mt-2 font-mono text-[12px] break-all text-ink">{connectFrom}/settings/integrations</p>
            ) : null}
          </Notice>
        ) : null}
        {connection ? (
          <div className="flex items-center gap-3">
            {connection.avatar_url ? (
              <Image
                src={connection.avatar_url}
                alt=""
                width={40}
                height={40}
                className="size-10 rounded-full border border-line"
              />
            ) : null}
            <div className="min-w-0 text-sm">
              <p className="font-medium text-ink">@{connection.login}</p>
              <p className="text-ink-muted">
                connected {formatRelative(connection.connected_at)} · {connection.scopes.join(", ") || "no scopes"}
              </p>
            </div>
          </div>
        ) : (
          <p className="text-sm leading-6 text-ink-muted">
            You will be sent to GitHub to authorize KIO. The resulting token is Fernet-encrypted in the
            database, never logged, never sent to any AI model, and never reaches this browser.
          </p>
        )}
        <div className="flex gap-2">
          {connection ? (
            <>
              <Button variant="secondary" size="sm" loading={connect.isPending} onClick={() => connect.mutate()}>
                Reconnect
              </Button>
              <Button
                variant="danger"
                size="sm"
                loading={disconnect.isPending}
                onClick={() => {
                  if (window.confirm("Disconnect GitHub? Connected repositories stay listed but cannot be synced.")) {
                    disconnect.mutate();
                  }
                }}
              >
                <Unplug className="size-3.5" aria-hidden /> Disconnect
              </Button>
            </>
          ) : (
            <Button loading={connect.isPending} onClick={() => connect.mutate()}>
              <Github className="size-4" aria-hidden /> Connect GitHub
            </Button>
          )}
        </div>
      </CardBody>
    </Card>
  );
}
