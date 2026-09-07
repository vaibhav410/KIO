import { PageHeader } from "@/components/layout/app-shell";
import { GitHubConnectCard } from "@/components/integrations/github-connect-card";
import { Notice } from "@/components/ui/notice";
import { ApiError } from "@/lib/api";
import { serverApi } from "@/lib/api-server";
import type { Me } from "@/lib/types";

export const metadata = { title: "Integrations" };
export const dynamic = "force-dynamic";

/** Every reason GitHub or KIO can send back, said in plain words with the way out. */
const reasons: Record<string, string> = {
  access_denied: "You cancelled the GitHub authorization. Nothing changed.",
  unauthorized: "The connection link expired or was tampered with. Start again.",
  dependency_unavailable: "GitHub was unreachable. Try again in a moment.",
  missing_code: "GitHub did not return an authorization code. Start again.",
  redirect_uri_mismatch:
    "The address you are using does not match the callback URL registered in the GitHub OAuth app. This is the usual cause when connecting from a phone on the local network - the callback must point at the same host you opened KIO on.",
  bad_verification_code: "That authorization code was already used or has expired. Start again.",
  incorrect_client_credentials:
    "The GitHub OAuth app's client id or secret is wrong. Check the backend configuration.",
  github_oauth: "The GitHub OAuth app is not configured on the backend yet.",
  validation_failed: "GitHub rejected the request. Start the connection again.",
};

export default async function IntegrationsPage({
  searchParams,
}: {
  searchParams: Promise<{ github?: string; reason?: string }>;
}) {
  const params = await searchParams;
  let me: Me | null = null;
  let loadError: string | null = null;
  try {
    me = await serverApi<Me>("/api/me");
  } catch (err) {
    loadError = err instanceof ApiError ? err.message : "Unexpected error.";
  }

  return (
    <>
      <PageHeader
        title="Integrations"
        description="KIO login is handled by Clerk. GitHub is connected separately and only for repository access."
      />
      {params.github === "connected" ? (
        <Notice tone="success" title="GitHub connected" className="mb-4">
          Your token is encrypted at rest. You can now add repositories.
        </Notice>
      ) : null}
      {params.github === "error" ? (
        <Notice tone="danger" title="GitHub connection failed" className="mb-4">
          {reasons[params.reason ?? ""] ?? `Reason: ${params.reason ?? "unknown"}`}
        </Notice>
      ) : null}
      {loadError ? (
        <Notice tone="warning" title="Could not load integration status" className="mb-4">
          {loadError}
        </Notice>
      ) : null}
      <div className="grid gap-4 md:grid-cols-2">
        <GitHubConnectCard connection={me?.github ?? null} />
        <div className="rounded-card border border-dashed border-line bg-card p-5 text-sm text-ink-muted">
          <p className="font-medium text-ink">More connectors coming</p>
          <p className="mt-1 leading-6">
            Slack, Vercel, Jira, Linear, Notion and Sentry - each behind the same
            explicit-approval gate as GitHub, and none of them able to write to a repository
            on its own.
          </p>
        </div>
      </div>
    </>
  );
}
