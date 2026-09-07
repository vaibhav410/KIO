import { CheckCircle2, Circle } from "lucide-react";
import Link from "next/link";
import type { ReactNode } from "react";

import { PageHeader } from "@/components/layout/app-shell";

/**
 * Honest status page for a module that ships in a later milestone. Shows what exists today,
 * what the module will do, and the one action available now - never a dead link.
 */
export function RoadmapPage({
  title,
  version,
  description,
  requirements,
  delivers,
  prerequisites,
  action,
}: {
  title: string;
  version: string;
  description: string;
  requirements: string[];
  delivers: string[];
  prerequisites: { label: string; done: boolean; href?: string }[];
  action?: ReactNode;
}) {
  return (
    <div className="space-y-6">
      <PageHeader
        title={title}
        description={description}
        action={
          <span className="rounded-control border border-line px-2 py-1 font-mono text-[11px] text-ink-muted">
            {version}
          </span>
        }
      />

      <div className="grid gap-4 md:grid-cols-2">
        <section className="rounded-card border border-line bg-card p-5">
          <p className="eyebrow text-primary">What you get</p>
          <ul className="mt-3 space-y-2 text-sm text-ink-muted">
            {delivers.map((d) => (
              <li key={d} className="flex gap-2">
                <span className="mt-2 size-1.5 shrink-0 rounded-full bg-primary" />
                {d}
              </li>
            ))}
          </ul>
          <p className="mt-4 font-mono text-[11px] text-ink-muted">SRS requirements · {requirements.join(" · ")}</p>
        </section>

        <section className="rounded-card border border-line bg-card p-5">
          <p className="eyebrow text-primary">Ready when</p>
          <ul className="mt-3 space-y-2 text-sm">
            {prerequisites.map((p) => (
              <li key={p.label} className="flex items-center gap-2">
                {p.done ? (
                  <CheckCircle2 className="size-4 text-success" aria-hidden />
                ) : (
                  <Circle className="size-4 text-ink-muted" aria-hidden />
                )}
                {p.href ? (
                  <Link href={p.href} className={p.done ? "text-ink-muted" : "text-ink hover:text-primary"}>
                    {p.label}
                  </Link>
                ) : (
                  <span className={p.done ? "text-ink-muted" : "text-ink"}>{p.label}</span>
                )}
              </li>
            ))}
          </ul>
          {action ? <div className="mt-4">{action}</div> : null}
        </section>
      </div>
    </div>
  );
}
