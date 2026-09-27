"use client";

import { useMutation } from "@tanstack/react-query";
import { Github, Unplug } from "lucide-react";
import Image from "next/image";
import { useRouter } from "next/navigation";
import { useState } from "react";

import { Button } from "@/components/ui/button";
import { ACTION, Field, IntegrationCard } from "@/components/integrations/integration-card";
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
    <IntegrationCard
      icon={<Github className="size-5" />}
      title="GitHub"
      description="Repository access for analysis and PR review. Scopes: repo, read:user, read:org."
      status={connection ? "connected" : "disconnected"}
      footer={
        connection ? (
          <>
            <Button
              variant="danger"
              loading={disconnect.isPending}
              className={ACTION}
              onClick={() => {
                if (window.confirm("Disconnect GitHub? Connected repositories stay listed but cannot be synced.")) {
                  disconnect.mutate();
                }
              }}
            >
              <Unplug className="size-4" aria-hidden /> Disconnect
            </Button>
            <Button variant="secondary" loading={connect.isPending} className={ACTION} onClick={() => connect.mutate()}>
              Reconnect
            </Button>
          </>
        ) : (
          <Button loading={connect.isPending} className={ACTION} onClick={() => connect.mutate()}>
            <Github className="size-4" aria-hidden /> Connect GitHub
          </Button>
        )
      }
    >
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
          <div className="min-w-0">
            <Field label="Account">@{connection.login}</Field>
            <p className="mt-1 text-[13px] text-ink-muted">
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
    </IntegrationCard>
  );
}
