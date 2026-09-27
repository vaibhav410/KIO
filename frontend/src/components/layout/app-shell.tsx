"use client";

import Link from "next/link";
import { usePathname } from "next/navigation";
import type { ReactNode } from "react";

import { KioMark } from "@/components/layout/kio-mark";
import { NAV_GROUPS, Sidebar } from "@/components/layout/sidebar";
import { cn } from "@/lib/utils";

/** The same destinations the sidebar offers, flattened for the phone nav. */
const mobileNav = NAV_GROUPS.flatMap((g) => g.items);

const titles: [prefix: string, title: string][] = [
  ["/dashboard", "Home"],
  ["/repos", "Repositories"],
  ["/pulls", "Pull requests"],
  ["/reviews", "PR reviews"],
  ["/docs", "Documentation"],
  ["/reports", "Weekly reports"],
  ["/deployments", "Deployments"],
  ["/security", "Security"],
  ["/settings/integrations", "Integrations"],
  ["/settings", "Settings"],
];

export function AppShell({ children }: { children: ReactNode }) {
  const pathname = usePathname();
  const title = titles.find(([p]) => pathname.startsWith(p))?.[1] ?? "KIO";
  return (
    <div className="flex min-h-screen">
      <Sidebar />
      <div className="flex min-w-0 flex-1 flex-col">
        <header className="flex h-12 shrink-0 items-center gap-3 border-b border-line bg-surface px-4 sm:px-6">
          {/* The sidebar carries the mark on desktop; on a phone it is hidden, so it goes here. */}
          <Link href="/dashboard" className="md:hidden" aria-label="KIO dashboard">
            <KioMark className="text-[13px]" />
          </Link>
          <span className="text-[13px] font-medium text-ink">{title}</span>
        </header>
        {/* The sidebar is desktop-only, so phones get the same destinations as a scrollable row. */}
        <nav
          aria-label="Sections"
          className="flex gap-1 overflow-x-auto border-b border-line bg-surface px-3 py-2 md:hidden"
        >
          {mobileNav.map(({ href, label }) => {
            const active = pathname === href || (href !== "/dashboard" && pathname.startsWith(href));
            return (
              <Link
                key={href}
                href={href}
                aria-current={active ? "page" : undefined}
                className={cn(
                  "shrink-0 rounded-control px-3 py-1.5 text-[12px] font-medium transition-colors",
                  active ? "bg-white/10 text-ink" : "text-ink-muted hover:text-ink",
                )}
              >
                {label}
              </Link>
            );
          })}
        </nav>
        <main className="mx-auto w-full min-w-0 max-w-[1100px] flex-1 px-4 py-6 sm:px-6 lg:px-8 lg:py-8">
          {children}
        </main>
      </div>
    </div>
  );
}

export function PageHeader({
  title,
  description,
  action,
}: {
  title: string;
  description?: ReactNode;
  action?: ReactNode;
}) {
  return (
    <div className="mb-6 flex flex-wrap items-end justify-between gap-4">
      <div className="min-w-0">
        <h1 className="text-[20px] font-semibold leading-7 tracking-tight text-ink">{title}</h1>
        {description ? <p className="mt-1 text-sm leading-6 text-ink-muted">{description}</p> : null}
      </div>
      {action ? <div>{action}</div> : null}
    </div>
  );
}
