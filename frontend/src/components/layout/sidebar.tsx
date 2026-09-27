"use client";

import { UserButton, useUser } from "@clerk/nextjs";
import {
  BookOpen,
  Compass,
  FileBarChart2,
  FolderGit2,
  Github,
  GitPullRequest,
  Home,
  Plug,
  Search,
  ShieldCheck,
  Triangle,
} from "lucide-react";
import Link from "next/link";
import { usePathname } from "next/navigation";
import type { ComponentType } from "react";

import { KioMark } from "@/components/layout/kio-mark";
import { AUTHOR, GITHUB_URL } from "@/lib/brand";
import { cn } from "@/lib/utils";

type Item = { href: string; label: string; icon: ComponentType<{ className?: string }>; badge?: string };
type Group = { title?: string; items: Item[] };

export const NAV_GROUPS: Group[] = [
  { items: [{ href: "/dashboard", label: "Home", icon: Home }] },
  {
    title: "Review",
    items: [
      { href: "/repos", label: "Repositories", icon: FolderGit2 },
      { href: "/pulls", label: "Pull requests", icon: GitPullRequest },
      { href: "/reviews", label: "PR reviews", icon: ShieldCheck },
      { href: "/settings/integrations", label: "Integrations", icon: Plug },
    ],
  },
  {
    title: "Insights",
    items: [
      { href: "/docs", label: "Documentation", icon: BookOpen },
      { href: "/reports", label: "Weekly reports", icon: FileBarChart2 },
      { href: "/deployments", label: "Deployments", icon: Triangle },
    ],
  },
  {
    title: "Open source",
    items: [
      { href: "/explore", label: "Explorer", icon: Compass },
      { href: "/security", label: "Security", icon: ShieldCheck },
    ],
  },
];

export function Sidebar() {
  const pathname = usePathname();
  const { user } = useUser();
  const handle = user?.username ?? user?.primaryEmailAddress?.emailAddress?.split("@")[0] ?? "workspace";

  return (
    <aside className="hidden w-60 shrink-0 flex-col border-r border-line bg-surface md:flex">
      <div className="flex h-12 items-center gap-2 px-3">
        <KioMark className="text-[13px]" />
        <span className="truncate text-[13px] font-semibold">{handle}</span>
        <span className="rounded-control border border-line px-1.5 py-0.5 font-mono text-[10px] text-ink-muted">Free</span>
      </div>

      <div className="px-3 pb-2">
        <Link
          href="/explore"
          className="flex h-8 items-center gap-2 rounded-control border border-line bg-card px-2.5 text-[13px] text-ink-muted hover:text-ink"
        >
          <Search className="size-3.5" aria-hidden /> Explore a public repo
        </Link>
      </div>

      <nav className="flex-1 space-y-4 overflow-y-auto px-3 py-2" aria-label="Primary">
        {NAV_GROUPS.map((g, gi) => (
          <div key={gi}>
            {g.title ? <p className="eyebrow mb-1 px-2 text-ink-muted/70">{g.title}</p> : null}
            <ul className="space-y-0.5">
              {g.items.map((item) => {
                const active = pathname === item.href || (item.href !== "/dashboard" && pathname.startsWith(item.href));
                const Icon = item.icon;
                return (
                  <li key={item.href}>
                    <Link
                      href={item.href}
                      aria-current={active ? "page" : undefined}
                      className={cn(
                        "flex h-8 items-center gap-2.5 rounded-control px-2 text-[13px] font-medium transition-colors",
                        active ? "bg-white/8 text-ink" : "text-ink-muted hover:bg-white/5 hover:text-ink",
                      )}
                    >
                      <Icon className="size-4" aria-hidden />
                      <span className="flex-1 truncate">{item.label}</span>
                      {item.badge ? (
                        <span className="rounded-control border border-line px-1.5 py-px font-mono text-[10px] text-ink-muted">
                          {item.badge}
                        </span>
                      ) : null}
                    </Link>
                  </li>
                );
              })}
            </ul>
          </div>
        ))}
      </nav>

      <div className="flex items-center gap-2 border-t border-line px-3 py-3">
        <UserButton appearance={{ elements: { avatarBox: "size-7" } }} />
        <div className="min-w-0 leading-tight">
          <p className="truncate text-[13px] font-medium text-ink">{user?.fullName ?? user?.firstName ?? "Signed in"}</p>
          <p className="truncate text-[11px] text-ink-muted">Owner</p>
        </div>
      </div>
      <a
        href={GITHUB_URL}
        target="_blank"
        rel="noreferrer"
        className="flex items-center justify-center gap-1.5 border-t border-line px-3 py-2 text-center font-mono text-[10px] text-ink-muted/70 hover:text-ink"
      >
        <Github className="size-3" aria-hidden /> Made by {AUTHOR}
      </a>
    </aside>
  );
}
