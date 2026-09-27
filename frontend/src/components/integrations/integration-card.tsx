import type { ReactNode } from "react";

import { Badge } from "@/components/ui/badge";
import { cn } from "@/lib/utils";

/**
 * The shell every connector card shares, so GitHub, Slack and Vercel read as one family.
 *
 * Matches the density of the rest of the dashboard's cards (see ui/card.tsx) rather than
 * standing out as oversized: a connector is set up once and then glanced at, so the card
 * should read at a glance, not dominate the page with empty space around a short status.
 * `h-full` + a pinned footer keep side-by-side cards the same height.
 */
export function IntegrationCard({
  icon,
  title,
  description,
  status,
  children,
  footer,
}: {
  icon: ReactNode;
  title: string;
  description: string;
  status: ConnectorStatus;
  children: ReactNode;
  footer?: ReactNode;
}) {
  const badge = STATUS[status];
  return (
    <section
      aria-labelledby={`${title.toLowerCase()}-title`}
      className="flex h-full flex-col rounded-card border border-line bg-card p-4 transition-colors hover:border-ink-muted/30 sm:p-5"
    >
      <header className="flex items-start gap-3">
        <span
          aria-hidden
          className="grid size-8 shrink-0 place-items-center rounded-control border border-line bg-surface text-ink"
        >
          {icon}
        </span>
        <div className="min-w-0 flex-1">
          <div className="flex flex-wrap items-center justify-between gap-x-3 gap-y-1.5">
            <h2 id={`${title.toLowerCase()}-title`} className="text-[14px] font-semibold leading-5 text-ink">
              {title}
            </h2>
            <Badge tone={badge.tone}>{badge.label}</Badge>
          </div>
          <p className="mt-0.5 text-[12.5px] leading-4 text-ink-muted">{description}</p>
        </div>
      </header>

      <div className="my-3.5 border-t border-line" />

      <div className="space-y-3">{children}</div>

      {footer ? (
        <div className="mt-4 flex flex-col-reverse gap-2 sm:flex-row sm:flex-wrap sm:justify-end">
          {footer}
        </div>
      ) : null}
    </section>
  );
}

export type ConnectorStatus = "disconnected" | "pending" | "connected" | "reauth";

const STATUS: Record<
  ConnectorStatus,
  { label: string; tone: "neutral" | "warning" | "success" | "danger" }
> = {
  disconnected: { label: "Not connected", tone: "neutral" },
  pending: { label: "Finish setup", tone: "warning" },
  connected: { label: "Connected", tone: "success" },
  reauth: { label: "Reconnect needed", tone: "danger" },
};

/** Map a backend connection onto the card's four visible states. */
export function statusOf(c: { status: string } | null): ConnectorStatus {
  if (!c) return "disconnected";
  if (c.status === "reauth_required") return "reauth";
  if (c.status === "pending_selection") return "pending";
  return "connected";
}

/** A labelled read-only value. Never used for anything secret. */
export function Field({ label, children }: { label: string; children: ReactNode }) {
  return (
    <div>
      <p className="text-[11px] font-medium uppercase tracking-[0.06em] text-ink-muted">{label}</p>
      <div className="mt-1 text-[13px] text-ink">{children}</div>
    </div>
  );
}

/** Comfortable, full-width-on-mobile sizing for the card's actions. */
export const ACTION = "h-9 w-full justify-center px-4 text-[13px] sm:w-auto";

export const SELECT =
  "h-9 w-full rounded-control border border-line bg-surface px-2.5 text-[13px] text-ink transition-colors hover:border-ink-muted/60 disabled:opacity-60";

export function LinkButton({
  href,
  children,
  className,
}: {
  href: string;
  children: ReactNode;
  className?: string;
}) {
  return (
    <a
      href={href}
      target="_blank"
      rel="noreferrer"
      className={cn(
        "inline-flex items-center gap-2 rounded-control border border-line bg-card text-sm font-medium text-ink transition-colors hover:border-ink-muted/60 hover:bg-white/5",
        ACTION,
        className,
      )}
    >
      {children}
    </a>
  );
}
