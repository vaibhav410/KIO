import { currentUser } from "@clerk/nextjs/server";
import { ArrowRight, FolderGit2, Github, Plug, Plus } from "lucide-react";
import Link from "next/link";

import { VerificationFlowArt } from "@/components/dashboard/verification-flow-art";
import { ApiError } from "@/lib/api";
import { serverApi } from "@/lib/api-server";
import type { Me, Repository, ReviewList } from "@/lib/types";

export const metadata = { title: "Home" };
export const dynamic = "force-dynamic";

export default async function DashboardHome() {
  const user = await currentUser();
  const name = user?.firstName ?? user?.username ?? "there";

  let me: Me | null = null;
  let repos: Repository[] = [];
  let stats: ReviewList["stats"] = { reviews: 0, findings: 0, high: 0, posted: 0, drafts: 0 };
  let degraded = false;
  try {
    me = await serverApi<Me>("/api/me");
    if (me.github) {
      const [r, reviews] = await Promise.all([serverApi<Repository[]>("/api/repos"), serverApi<ReviewList>("/api/pr/reviews")]);
      repos = r;
      stats = reviews.stats;
    }
  } catch (err) {
    degraded = err instanceof ApiError ? err.isUnavailable || err.status === 0 : true;
  }
  const githubConnected = Boolean(me?.github);

  return (
    <div className="space-y-8">
      <div>
        <h1 className="text-[22px] font-semibold tracking-tight text-ink">Welcome back, {name}</h1>
        <p className="mt-1 text-sm text-ink-muted">
          A snapshot of your review activity, plus quick ways to set up and get more from KIO.
        </p>
        {degraded ? (
          <p className="mt-2 text-[13px] text-sev-medium">
            The backend is warming up or recovering a dependency - numbers below may be incomplete.
          </p>
        ) : null}
      </div>

      <section>
        <h2 className="mb-3 text-[13px] font-medium text-ink">Key metrics</h2>
        <div className="grid gap-4 md:grid-cols-3">
          <Metric title="Repositories connected" value={repos.length} note={githubConnected ? `${repos.filter((r) => r.analysis_status === "done").length} analyzed` : "connect GitHub to begin"} />
          <Metric title="Pull requests reviewed" value={stats.reviews} note={`${stats.drafts} drafts awaiting approval · ${stats.posted} posted`} />
          <Metric title="Issues caught" value={stats.findings} note={`${stats.high} high severity`} />
        </div>
        <div className="mt-4 grid gap-4 md:grid-cols-3">
          <QuickAction href="/repos" icon={Plus} title="Add repositories" body="Connect repos to start reviewing." />
          <QuickAction href="/settings/integrations" icon={Github} title={githubConnected ? "GitHub connected" : "Connect GitHub"} body={githubConnected ? `Signed in as @${me?.github?.login}` : "Repository access, encrypted at rest."} />
          <QuickAction href="/explore" icon={Plug} title="Explore a public repo" body="Mind map + difficulty-tagged issues, no GitHub needed." />
        </div>
      </section>

      <section>
        <h2 className="mb-3 text-[13px] font-medium text-ink">Recommended actions</h2>
        <div className="divide-y divide-line overflow-hidden rounded-card border border-line bg-card">
          <Recommended
            done={githubConnected}
            title="Connect your GitHub account"
            body="KIO only asks for the repository scopes you choose. Login stays with Clerk."
            action={{ href: "/settings/integrations", label: githubConnected ? "Manage" : "Connect" }}
          />
          <Recommended
            done={repos.length > 0}
            title="Bring in your first repository"
            body="Pick the repos KIO should know about. Add or remove them any time - nothing changes on GitHub."
            action={{ href: "/repos", label: repos.length > 0 ? "View repos" : "Add repo" }}
          />
          <Recommended
            done={repos.some((r) => r.analysis_status === "done")}
            title="Run repository analysis"
            body="Builds the graph of files, symbols, imports and tests that every review reads from."
            action={{ href: "/repos", label: repos.some((r) => r.analysis_status === "done") ? "View" : "Analyze" }}
          />
          <Recommended
            done={stats.reviews > 0}
            title="Review your first pull request"
            body="Pick an open PR. KIO drafts findings with evidence; you approve before anything reaches GitHub."
            action={{ href: "/reviews", label: stats.reviews > 0 ? "Reviews" : "Start" }}
          />
        </div>
      </section>

      <section>
        <h2 className="mb-3 text-[13px] font-medium text-ink">What&apos;s new</h2>
        <div className="grid overflow-hidden rounded-card border border-line bg-card md:grid-cols-[1fr_1fr]">
          <div className="p-6">
            <p className="eyebrow text-primary">next up</p>
            <h3 className="mt-3 text-[20px] font-semibold tracking-tight text-ink">Verified fixes, not just suggestions</h3>
            <p className="mt-2 text-sm leading-6 text-ink-muted">
              Every proposed fix will pass through nine stages - patch validation, static checks, baseline tests,
              regression check, AI re-review - before a deterministic verdict engine says PASS, PARTIAL, FAIL or
              NEEDS MANUAL. You approve; KIO never merges.
            </p>
            <Link href="/repos" className="mt-4 inline-flex items-center gap-1.5 text-sm font-medium text-primary hover:text-primary-strong">
              Get ready: connect a repository <ArrowRight className="size-3.5" aria-hidden />
            </Link>
          </div>
          <div className="flex items-center justify-center border-t border-line bg-surface p-6 md:border-l md:border-t-0">
            <VerificationFlowArt />
          </div>
        </div>
      </section>
    </div>
  );
}

function Metric({ title, value, note }: { title: string; value: number; note: string }) {
  return (
    <div className="rounded-card border border-line bg-card">
      <p className="border-b border-line px-4 py-3 text-[13px] font-medium text-ink">{title}</p>
      <div className="px-4 py-4">
        <p className="text-[24px] font-semibold leading-none text-ink">
          {value} <span className="ml-1 text-[11px] font-normal text-ink-muted">total</span>
        </p>
        <p className="mt-3 font-mono text-[11px] text-ink-muted">{note}</p>
      </div>
    </div>
  );
}

function QuickAction({
  href,
  icon: Icon,
  title,
  body,
}: {
  href: string;
  icon: typeof Plus;
  title: string;
  body: string;
}) {
  return (
    <Link href={href} className="flex items-center gap-3 rounded-card border border-line bg-card px-4 py-3 transition-colors hover:border-ink-muted/60">
      <span className="flex size-9 shrink-0 items-center justify-center rounded-full border border-line bg-surface text-ink-muted">
        <Icon className="size-4" aria-hidden />
      </span>
      <span className="min-w-0">
        <span className="block text-[13px] font-medium text-ink">{title}</span>
        <span className="block truncate text-[12px] text-ink-muted">{body}</span>
      </span>
    </Link>
  );
}

function Recommended({
  done,
  title,
  body,
  action,
}: {
  done: boolean;
  title: string;
  body: string;
  action: { href?: string; label: string };
}) {
  return (
    <div className="flex items-center gap-4 px-5 py-4">
      <span
        className={`flex size-8 shrink-0 items-center justify-center rounded-full border ${
          done ? "border-success/40 bg-success-soft text-success" : "border-line bg-surface text-ink-muted"
        }`}
        aria-label={done ? "done" : "to do"}
      >
        {done ? "✓" : <FolderGit2 className="size-3.5" aria-hidden />}
      </span>
      <div className="min-w-0 flex-1">
        <p className="text-[15px] font-medium text-ink">{title}</p>
        <p className="text-[13px] text-ink-muted">{body}</p>
      </div>
      {action.href ? (
        <Link href={action.href} className="rounded-control border border-line bg-surface px-3 py-1.5 text-[13px] font-medium text-ink hover:border-ink-muted/60">
          {action.label}
        </Link>
      ) : (
        <span className="rounded-control border border-line px-3 py-1.5 font-mono text-[12px] text-ink-muted">{action.label}</span>
      )}
    </div>
  );
}
