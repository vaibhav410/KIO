"use client";

import { useMutation } from "@tanstack/react-query";
import { Hash, Send, Unplug } from "lucide-react";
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

type Mode = "webhook" | "bot";

export function SlackConnectCard({ connection }: { connection: Connection | null }) {
  const { request } = useApi();
  const router = useRouter();
  const [mode, setMode] = useState<Mode>("webhook");
  const [webhookUrl, setWebhookUrl] = useState("");
  const [botToken, setBotToken] = useState("");
  const [channel, setChannel] = useState("");
  const [error, setError] = useState<string | null>(null);
  const [sent, setSent] = useState(false);

  const fail = (fallback: string) => (err: unknown) => {
    setSent(false);
    setError(err instanceof ApiError ? err.message : fallback);
  };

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
      // Nothing secret stays in the page once it has been stored, encrypted, on the backend.
      setWebhookUrl("");
      setBotToken("");
      setError(null);
      router.refresh();
    },
    onError: fail("Could not connect Slack."),
  });

  const test = useMutation({
    mutationFn: () => request<void>("/api/connections/slack/test", { method: "POST" }),
    onSuccess: () => {
      setSent(true);
      setError(null);
      router.refresh();
    },
    onError: fail("Could not send the test message."),
  });

  const disconnect = useMutation({
    mutationFn: () => request<void>("/api/connections/slack", { method: "DELETE" }),
    onSuccess: () => {
      setSent(false);
      setError(null);
      router.refresh();
    },
    onError: fail("Could not disconnect Slack."),
  });

  const busy = connect.isPending || test.isPending || disconnect.isPending;

  return (
    <Card>
      <CardHeader
        title={
          <span className="flex items-center gap-2">
            <Hash className="size-4" aria-hidden /> Slack
          </span>
        }
        description="Weekly reports delivered to a channel. Outbound only - KIO cannot read your workspace."
        action={
          connection ? <Badge tone="success">Connected</Badge> : <Badge tone="neutral">Not connected</Badge>
        }
      />
      <CardBody className="space-y-4">
        {error ? <Notice tone="danger">{error}</Notice> : null}
        {sent && !error ? <Notice tone="success">Test message sent. Check the channel.</Notice> : null}

        {connection ? (
          <>
            <dl className="space-y-1 text-sm">
              <div className="flex gap-2">
                <dt className="text-ink-muted">Posting to</dt>
                <dd className="font-medium">{connection.target_label ?? "Slack"}</dd>
              </div>
              <div className="flex gap-2">
                <dt className="text-ink-muted">Last delivery</dt>
                <dd>
                  {connection.last_used_at ? formatRelative(connection.last_used_at) : "not yet"}
                  {connection.last_status === "failed" ? " · failed" : ""}
                </dd>
              </div>
            </dl>
            {connection.last_status === "failed" && connection.last_error ? (
              <Notice tone="warning" title="Slack refused the last message">
                {connection.last_error}
              </Notice>
            ) : null}
            <div className="flex flex-wrap gap-2">
              <Button onClick={() => test.mutate()} loading={test.isPending} disabled={busy}>
                <Send className="size-3.5" aria-hidden /> Send test message
              </Button>
              <Button
                variant="ghost"
                onClick={() => disconnect.mutate()}
                loading={disconnect.isPending}
                disabled={busy}
              >
                <Unplug className="size-3.5" aria-hidden /> Disconnect
              </Button>
            </div>
          </>
        ) : (
          <form
            className="space-y-3"
            onSubmit={(e) => {
              e.preventDefault();
              connect.mutate();
            }}
          >
            <div className="flex gap-2" role="group" aria-label="Slack connection type">
              {(["webhook", "bot"] as const).map((m) => (
                <button
                  key={m}
                  type="button"
                  onClick={() => setMode(m)}
                  aria-pressed={mode === m}
                  className={`rounded-control border px-3 py-1.5 text-[13px] ${
                    mode === m
                      ? "border-accent bg-accent-soft text-ink"
                      : "border-line text-ink-muted hover:text-ink"
                  }`}
                >
                  {m === "webhook" ? "Incoming webhook" : "Bot token"}
                </button>
              ))}
            </div>

            {mode === "webhook" ? (
              <label className="block space-y-1">
                <span className="text-sm text-ink-muted">Webhook URL</span>
                <input
                  value={webhookUrl}
                  onChange={(e) => setWebhookUrl(e.target.value)}
                  placeholder="https://hooks.slack.com/services/…"
                  className={INPUT}
                  autoComplete="off"
                  spellCheck={false}
                />
                <span className="block text-[12px] leading-5 text-ink-muted">
                  In Slack: your app → Incoming Webhooks → Add New Webhook to Workspace. Pick a
                  channel, not the app&apos;s direct-message tab.
                </span>
              </label>
            ) : (
              <>
                <label className="block space-y-1">
                  <span className="text-sm text-ink-muted">Bot token</span>
                  <input
                    value={botToken}
                    onChange={(e) => setBotToken(e.target.value)}
                    placeholder="xoxb-…"
                    className={INPUT}
                    autoComplete="off"
                    spellCheck={false}
                  />
                </label>
                <label className="block space-y-1">
                  <span className="text-sm text-ink-muted">Channel</span>
                  <input
                    value={channel}
                    onChange={(e) => setChannel(e.target.value)}
                    placeholder="#kio-reports"
                    className={INPUT}
                    autoComplete="off"
                    spellCheck={false}
                  />
                  <span className="block text-[12px] leading-5 text-ink-muted">
                    Invite the bot first: type <code>/invite @your-bot</code> in that channel.
                  </span>
                </label>
              </>
            )}

            <Button type="submit" loading={connect.isPending} disabled={busy}>
              Connect Slack
            </Button>
            <p className="text-[12px] leading-5 text-ink-muted">
              KIO checks the credentials with Slack before saving them, and stores them
              encrypted. They are never shown again.
            </p>
          </form>
        )}
      </CardBody>
    </Card>
  );
}
