import Link from "next/link";
import type { ReactNode } from "react";

import { KioMark } from "@/components/layout/kio-mark";

/**
 * Split auth layout: a dark story panel on the left, the Clerk form on the right.
 * The illustration is code-built (context graph), never a third-party asset.
 */
export function AuthSplit({
  title,
  subtitle,
  footer,
  children,
}: {
  title: string;
  subtitle: string;
  footer: ReactNode;
  children: ReactNode;
}) {
  return (
    <div className="grid min-h-screen lg:grid-cols-[1.45fr_1fr]">
      <section className="bg-grid relative hidden flex-col justify-between p-10 lg:flex">
        <Link href="/" className="flex items-center gap-2">
          <KioMark className="text-[15px]" />
        </Link>

        <div className="mx-auto w-full max-w-xl text-center">
          <ContextGraph />
          <h1 className="display mt-10 text-[40px] text-ink md:text-[48px]">
            You&apos;re a few clicks away from reviews that read the whole story.
          </h1>
          <p className="mt-5 font-mono text-[15px] text-ink-muted">
            Context-aware findings, sandbox-verified fixes, your approval.
          </p>
          <div className="mt-6 flex flex-wrap justify-center gap-2">
            <Pill>Free forever</Pill>
            <Pill>No credit card</Pill>
            <Pill>Never writes to your repo</Pill>
          </div>
        </div>

        <p className="font-mono text-[11px] text-ink-muted">Made by Vaibhav Kumar Kanojia</p>
      </section>

      <section className="flex flex-col items-center justify-center border-l border-line bg-card px-6 py-12">
        <div className="mb-6 flex items-center gap-2 lg:hidden">
          <KioMark className="text-[15px]" />
        </div>
        <div className="w-full max-w-sm text-center">
          <h2 className="text-[24px] font-semibold tracking-tight text-ink">{title}</h2>
          <p className="mt-1 text-[15px] text-ink-muted">{subtitle}</p>
        </div>
        <div className="mt-6 w-full max-w-sm">{children}</div>
        <div className="mt-8 max-w-sm text-center text-[13px] text-ink-muted">{footer}</div>
        <p className="mt-10 max-w-sm text-center text-[11px] leading-5 text-ink-muted/80">
          Signing in creates your KIO account. GitHub is connected separately from Integrations and only
          with the repository scopes you choose.
        </p>
      </section>
    </div>
  );
}

function Pill({ children }: { children: string }) {
  return (
    <span className="rounded-control border border-line bg-card px-3 py-1 text-[13px] font-medium text-ink">
      {children}
    </span>
  );
}

/** Relevant image: a changed file (center) and the context KIO pulls around it. */
function ContextGraph() {
  const around = [
    ["tests", 60, 50], ["imports", 260, 50], ["callers", 40, 150], ["models", 280, 150], ["routes", 160, 220],
  ] as const;
  return (
    <svg viewBox="0 0 320 250" className="mx-auto w-full max-w-sm" aria-hidden>
      {around.map(([label, x, y]) => (
        <g key={label}>
          <line x1="160" y1="125" x2={x} y2={y} stroke="#30A46C" strokeOpacity="0.35" strokeWidth="1.5" />
          <rect x={x - 34} y={y - 14} width="68" height="28" rx="4" fill="#221F26" stroke="#2F2B35" />
          <text x={x} y={y + 4} textAnchor="middle" fontSize="11" fontFamily="var(--font-geist-mono)" fill="#B5B2B9">
            {label}
          </text>
        </g>
      ))}
      <rect x="100" y="100" width="120" height="50" rx="6" fill="#113B29" stroke="#30A46C" />
      <text x="160" y="121" textAnchor="middle" fontSize="11" fontFamily="var(--font-geist-mono)" fill="#FFFFFF">
        api/coupons.py
      </text>
      <text x="160" y="138" textAnchor="middle" fontSize="10" fontFamily="var(--font-geist-mono)" fill="#19D59E">
        +12 −4 · changed
      </text>
    </svg>
  );
}
