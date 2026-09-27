import { notFound } from "next/navigation";

import type { Connection } from "@/lib/types";

import { deployments, docs, pullDetail, pullInbox, reports, repos, review, schedules } from "@/app/dev-preview/fixtures";
import { AppShell, PageHeader } from "@/components/layout/app-shell";
import { DeploymentDetail } from "@/components/deployments/deployment-detail";
import { DeploymentsPanel } from "@/components/deployments/deployments-panel";
import { DocsPanel } from "@/components/docs/docs-panel";
import { GitHubConnectCard } from "@/components/integrations/github-connect-card";
import { SlackConnectCard } from "@/components/integrations/slack-connect-card";
import { VercelConnectCard } from "@/components/integrations/vercel-connect-card";
import { PrDetail } from "@/components/pulls/pr-detail";
import { EmptyState } from "@/components/ui/empty-state";
import { Notice } from "@/components/ui/notice";
import { PullInboxView } from "@/components/pulls/pull-inbox";
import { ReportsPanel } from "@/components/reports/reports-panel";
import { AddRepoPanel } from "@/components/repos/add-repo-panel";
import { RepoList } from "@/components/repos/repo-list";
import { NewReviewPanel } from "@/components/reviews/new-review-panel";
import { ReviewWorkspace } from "@/components/reviews/review-workspace";

/**
 * Layout harness for the signed-in pages.
 *
 * The dashboard sits behind Clerk, so the browser suite cannot open it - which is how a phone
 * ended up seeing layout breakage that no test caught. This route mounts the same components
 * with fixture props, inside the real shell, so their layout can be measured at any width
 * without a session.
 *
 * It does not reach a production deployment: the route 404s in a production build unless
 * ENABLE_DEV_PREVIEW is set, which only CI does so the layout suite can run against the
 * built app. `npm run dev` always serves it.
 */
export const dynamic = "force-static";

const slackOAuth: Connection = {
  provider: "slack",
  target_label: "KIO · #kio-reports",
  auth_method: "oauth",
  status: "active",
  account_name: "KIO",
  selected_id: "C001",
  selected_name: "#kio-reports",
  enabled: true,
  connected_at: "2026-09-20T09:00:00Z",
  last_used_at: "2026-09-26T07:00:00Z",
  last_status: "ok",
  last_error: null,
};

const vercelOAuth: Connection = {
  provider: "vercel",
  target_label: "vaibhav410 · kio",
  auth_method: "oauth",
  status: "active",
  account_name: "vaibhav410",
  selected_id: "prj_kio",
  selected_name: "kio",
  enabled: true,
  connected_at: "2026-09-20T09:00:00Z",
  last_used_at: "2026-09-26T07:00:00Z",
  last_status: "ok",
  last_error: null,
};

export default function PreviewPage() {
  if (process.env.NODE_ENV === "production" && process.env.ENABLE_DEV_PREVIEW !== "1") notFound();

  return (
    <AppShell>
      <div className="space-y-10">
        <section data-preview="repos-page">
          <PageHeader
            title="Repositories"
            description="Connected as @vaibhav410."
            action={<AddRepoPanel />}
          />
          <RepoList repos={repos} />
        </section>

        <section data-preview="reviews-page">
          <PageHeader title="PR reviews" description="3 reviews · 5 findings (2 high) · 1 draft" />
          <NewReviewPanel repos={repos} />
        </section>

        <section data-preview="review-detail">
          <PageHeader
            title={`#${review.pr_number} ${review.pr_title ?? ""}`}
            description={<span className="font-mono">vaibhav410/kio</span>}
          />
          <ReviewWorkspace
            review={review}
            repoName="vaibhav410/kio"
            repoHtmlUrl="https://github.com/vaibhav410/kio"
          />
        </section>
        {/* Both halves of the integrations page: connected, and the disconnected state a
            user lands on after clicking Disconnect - which is where a phone showed trouble. */}
        <section data-preview="integrations-connected">
          <PageHeader
            title="Integrations"
            description="KIO login is handled by Clerk. GitHub is connected separately and only for repository access."
          />
          <Notice tone="success" title="GitHub connected" className="mb-4">
            Your token is encrypted at rest. You can now add repositories.
          </Notice>
          <div className="grid gap-4 md:grid-cols-2">
            <GitHubConnectCard
              connection={{
                login: "vaibhav410",
                avatar_url: null,
                scopes: ["repo", "read:user", "read:org"],
                connected_at: "2026-09-07T10:00:00Z",
              }}
            />
            <SlackConnectCard connection={null} oauthAvailable />
            <VercelConnectCard connection={null} oauthAvailable />
            <SlackConnectCard connection={{ ...slackOAuth, status: "pending_selection", selected_id: null, selected_name: null }} oauthAvailable flash="connected" />
            <SlackConnectCard connection={slackOAuth} oauthAvailable />
            <VercelConnectCard connection={vercelOAuth} oauthAvailable />
            <SlackConnectCard
              connection={{ ...slackOAuth, status: "reauth_required", last_status: "failed", last_error: "Slack rejected the access token - it was revoked or has expired. Reconnect Slack." }}
              oauthAvailable
            />
          </div>
        </section>

        <section data-preview="integrations-disconnected">
          <Notice tone="danger" title="GitHub connection failed" className="mb-4">
            The address you are using does not match the callback URL registered in the GitHub
            OAuth app. This is the usual cause when connecting from a phone on the local
            network - the callback must point at the same host you opened KIO on.
          </Notice>
          <Notice tone="warning" title="Could not load integration status" className="mb-4">
            The backend is recovering a dependency. This resolves itself - refresh in a moment.
          </Notice>
          <div className="grid gap-4 md:grid-cols-2">
            <GitHubConnectCard connection={null} />
          </div>
          <div className="mt-4">
            <EmptyState
              title="GitHub is not connected yet"
              description="KIO analyzes and reviews repositories you explicitly connect. Your GitHub token is encrypted at rest and never leaves the backend."
              action={
                <span className="inline-flex h-9 items-center gap-2 rounded-control bg-primary px-4 text-sm font-semibold text-ink-inverse">
                  Connect GitHub
                </span>
              }
            />
          </div>
        </section>

        <section data-preview="pulls-page">
          <PageHeader title="Pull requests" description="Open pull requests across your account." />
          <PullInboxView initial={pullInbox} />
        </section>

        <section data-preview="pull-detail">
          <PageHeader title={`#${pullDetail.number} ${pullDetail.title}`} />
          <PrDetail pr={pullDetail} />
        </section>

        <section data-preview="docs-page">
          <PageHeader title="Documentation" description="Generated from the stored analysis." />
          <DocsPanel repos={repos} initialDocs={docs} />
        </section>

        <section data-preview="reports-page">
          <PageHeader title="Weekly reports" description="On demand and on schedule." />
          <ReportsPanel repos={repos} initialReports={reports} initialSchedules={schedules} />
        </section>

        <section data-preview="deployments-page">
          <PageHeader title="Deployments" description="Vercel deployments, with KIO's diagnosis of anything that failed." />
          <DeploymentsPanel initial={deployments} />
        </section>

        <section data-preview="deployment-detail-failed">
          <PageHeader title={deployments[1]!.commit_message ?? "Deployment"} />
          <DeploymentDetail initial={deployments[1]!} />
        </section>

        <section data-preview="deployment-detail-ready">
          <PageHeader title={deployments[0]!.commit_message ?? "Deployment"} />
          <DeploymentDetail initial={deployments[0]!} />
        </section>
      </div>
    </AppShell>
  );
}
