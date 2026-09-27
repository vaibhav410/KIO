"use client";

import { useMutation, useQuery } from "@tanstack/react-query";
import { Hash, RefreshCw, Send, Unplug } from "lucide-react";
import { useRouter } from "next/navigation";
import { useState } from "react";

import {
  ACTION,
  Field,
  IntegrationCard,
  SELECT,
  statusOf,
} from "@/components/integrations/integration-card";
import { Button } from "@/components/ui/button";
import { Notice } from "@/components/ui/notice";
import { ApiError } from "@/lib/api";
import type { Connection, ConnectorResource } from "@/lib/types";
import { useApi } from "@/lib/use-api";
import { formatRelative } from "@/lib/utils";

/** What the OAuth callback reported, in words a person can act on. Never provider text. */
const FLASH: Record<string, { tone: "success" | "danger" | "warning"; text: string }> = {
  connected: { tone: "success", text: "Slack connected successfully. Choose the channel for your reports." },
  access_denied: { tone: "warning", text: "Slack connection was cancelled. Try again." },
  unauthorized: { tone: "danger", text: "The connection link expired or was already used. Start again." },
  validation_failed: { tone: "danger", text: "Slack did not accept the authorization. Try again." },
  dependency_unavailable: { tone: "danger", text: "Slack could not be reached. Try again in a moment." },
};

const INPUT =
  "h-9 w-full rounded-control border border-line bg-surface px-2.5 font-mono text-[12.5px] outline-none placeholder:text-ink-muted focus:border-accent";

const message = (err: unknown, fallback: string) => (err instanceof ApiError ? err.message : fallback);

export function SlackConnectCard({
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
    flash ? (FLASH[flash] ?? { tone: "danger", text: "Slack connection failed. Try again." }) : null,
  );
  const status = statusOf(connection);
  const isOAuth = connection?.auth_method === "oauth";
  const canPick = isOAuth && status !== "reauth";

  const connect = useMutation({
    mutationFn: () => request<{ authorize_url: string }>("/api/connections/slack/authorize"),
    onSuccess: ({ authorize_url }) => window.location.assign(authorize_url),
    onError: (err) => setNotice({ tone: "danger", text: message(err, "Could not start the Slack connection.") }),
  });

  const channels = useQuery({
    queryKey: ["slack-channels"],
    queryFn: () => request<{ items: ConnectorResource[] }>("/api/connections/slack/resources"),
    enabled: canPick,
    staleTime: 60_000,
    retry: false,
  });

  const select = useMutation({
    mutationFn: (id: string) =>
      request<Connection>("/api/connections/slack/selection", { method: "PUT", body: { id } }),
    onSuccess: (c) => {
      setNotice({ tone: "success", text: `Reports will be posted to ${c.selected_name ?? "that channel"}.` });
      router.refresh();
    },
    onError: (err) => setNotice({ tone: "danger", text: message(err, "Could not save the channel.") }),
  });

  const test = useMutation({
    mutationFn: () => request<void>("/api/connections/slack/test", { method: "POST" }),
    onSuccess: () => {
      setNotice({ tone: "success", text: "Test message sent." });
      router.refresh();
    },
    onError: (err) => {
      setNotice({ tone: "danger", text: message(err, "Could not send the test message.") });
      router.refresh();
    },
  });

  const disconnect = useMutation({
    mutationFn: () => request<void>("/api/connections/slack", { method: "DELETE" }),
    onSuccess: () => {
      setNotice(null);
      router.refresh();
    },
    onError: (err) => setNotice({ tone: "danger", text: message(err, "Could not disconnect Slack.") }),
  });

  const busy = connect.isPending || select.isPending || test.isPending || disconnect.isPending;
  const connectLabel = connect.isPending ? "Connecting…" : status === "reauth" ? "Reconnect Slack" : "Connect Slack";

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
        <Button
          variant="secondary"
          onClick={() => test.mutate()}
          loading={test.isPending}
          disabled={busy}
          className={ACTION}
        >
          <Send className="size-4" aria-hidden /> {test.isPending ? "Sending test message…" : "Send test message"}
        </Button>
      ) : null}
    </>
  );

  return (
    <IntegrationCard
      icon={<Hash className="size-5" />}
      title="Slack"
      description="Connect KIO with your team workspace. Weekly reports arrive in the channel you choose."
      status={status}
      footer={footer}
    >
      {notice ? (
        <Notice tone={notice.tone}>{notice.text}</Notice>
      ) : null}

      {!connection ? (
        <>
          <p className="text-sm leading-6 text-ink-muted">
            Install KIO in your Slack workspace, then pick a channel. KIO only posts its own reports
            - it never reads your messages.
          </p>
          {!oauthAvailable ? (
            <Notice tone="warning">Slack sign-in is not set up on this KIO server yet.</Notice>
          ) : null}
          <DeveloperFallback onConnected={() => router.refresh()} />
        </>
      ) : null}

      {connection && status === "reauth" ? (
        <Notice tone="warning" title="Slack connection expired">
          {connection.last_error ?? "Slack no longer accepts KIO's access."} Reconnect to keep receiving reports.
        </Notice>
      ) : null}

      {connection && isOAuth ? (
        <>
          <Field label="Workspace">{connection.account_name ?? "Slack"}</Field>
          <div>
            <label htmlFor="slack-channel" className="text-[12px] font-medium uppercase tracking-[0.08em] text-ink-muted">
              Channel
            </label>
            <div className="mt-1.5">
              {channels.isLoading ? (
                <p className="text-sm text-ink-muted" role="status">
                  Loading channels…
                </p>
              ) : channels.isError ? (
                <Notice tone="danger">{message(channels.error, "Unable to load Slack channels. Reconnect Slack.")}</Notice>
              ) : (
                <select
                  id="slack-channel"
                  className={SELECT}
                  value={connection.selected_id ?? ""}
                  disabled={!canPick || busy}
                  onChange={(e) => e.target.value && select.mutate(e.target.value)}
                >
                  <option value="" disabled>
                    Select a channel
                  </option>
                  {(channels.data?.items ?? []).map((c) => (
                    <option key={c.id} value={c.id}>
                      {c.name}
                    </option>
                  ))}
                </select>
              )}
            </div>
          </div>
          {connection.last_used_at && status === "connected" ? (
            <p className="text-[13px] text-ink-muted">
              Last delivery {formatRelative(connection.last_used_at)}
              {connection.last_status === "failed" ? " · failed" : ""}
            </p>
          ) : null}
        </>
      ) : null}

      {connection && !isOAuth ? (
        <>
          <Field label="Posting to">{connection.target_label ?? "Slack"}</Field>
          <p className="text-[13px] leading-5 text-ink-muted">
            Connected with a pasted {connection.selected_id ? "bot token" : "webhook"}.
            {oauthAvailable ? " Disconnect and use Connect Slack to switch to the managed connection." : ""}
          </p>
          {connection.last_status === "failed" && connection.last_error ? (
            <Notice tone="warning" title="Slack refused the last message">
              {connection.last_error}
            </Notice>
          ) : null}
        </>
      ) : null}
    </IntegrationCard>
  );
}

/**
 * Pasting a webhook or bot token still works - it is how KIO is developed and tested, and how
 * connections made before OAuth keep working (ADR-0015). It is tucked away, not offered first.
 */
function DeveloperFallback({ onConnected }: { onConnected: () => void }) {
  const { request } = useApi();
  const [mode, setMode] = useState<"webhook" | "bot">("webhook");
  const [webhookUrl, setWebhookUrl] = useState("");
  const [botToken, setBotToken] = useState("");
  const [channel, setChannel] = useState("");
  const [error, setError] = useState<string | null>(null);

  const connect = useMutation({
    mutationFn: () =>
      request<Connection>("/api/connections/slack", {
        method: "PUT",
        body:
          mode === "webhook"
            ? { mode, webhook_url: webhookUrl.trim() }
            : { mode, bot_token: botToken.trim(), channel: channel.trim() },
      }),
    onSuccess: () => {
      setWebhookUrl("");
      setBotToken("");
      setError(null);
      onConnected();
    },
    onError: (err) => setError(message(err, "Could not connect Slack.")),
  });

  return (
    <details className="group rounded-control border border-line px-3 py-2.5">
      <summary className="cursor-pointer text-[13px] text-ink-muted hover:text-ink">
        For developers: use a webhook or bot token instead
      </summary>
      <form
        className="mt-4 space-y-3"
        onSubmit={(e) => {
          e.preventDefault();
          connect.mutate();
        }}
      >
        {error ? <Notice tone="danger">{error}</Notice> : null}
        <div className="flex gap-2" role="group" aria-label="Slack connection type">
          {(["webhook", "bot"] as const).map((m) => (
            <button
              key={m}
              type="button"
              onClick={() => setMode(m)}
              aria-pressed={mode === m}
              className={`rounded-control border px-3 py-1.5 text-[13px] ${
                mode === m ? "border-accent bg-accent-soft text-ink" : "border-line text-ink-muted hover:text-ink"
              }`}
            >
              {m === "webhook" ? "Incoming webhook" : "Bot token"}
            </button>
          ))}
        </div>
        {mode === "webhook" ? (
          <input
            aria-label="Webhook URL"
            value={webhookUrl}
            onChange={(e) => setWebhookUrl(e.target.value)}
            placeholder="https://hooks.slack.com/services/…"
            className={INPUT}
            autoComplete="off"
            spellCheck={false}
          />
        ) : (
          <>
            <input
              aria-label="Bot token"
              value={botToken}
              onChange={(e) => setBotToken(e.target.value)}
              placeholder="xoxb-…"
              className={INPUT}
              autoComplete="off"
              spellCheck={false}
            />
            <input
              aria-label="Channel"
              value={channel}
              onChange={(e) => setChannel(e.target.value)}
              placeholder="#kio-reports"
              className={INPUT}
              autoComplete="off"
              spellCheck={false}
            />
          </>
        )}
        <Button type="submit" variant="secondary" loading={connect.isPending}>
          Connect with {mode === "webhook" ? "webhook" : "bot token"}
        </Button>
      </form>
    </details>
  );
}
