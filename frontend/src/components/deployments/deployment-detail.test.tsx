import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { render, waitFor } from "@testing-library/react";
import { afterEach, describe, expect, it, vi } from "vitest";

import { DeploymentDetail } from "@/components/deployments/deployment-detail";
import type { Deployment } from "@/lib/types";

// DeploymentDetail calls useApi(), which resolves a Clerk token before every request. The
// component itself has nothing to do with auth, so the token is stubbed rather than wiring
// up a real ClerkProvider.
vi.mock("@clerk/nextjs", () => ({
  useAuth: () => ({ getToken: async () => "test-token" }),
}));

function deployment(overrides: Partial<Deployment> = {}): Deployment {
  return {
    id: "dpl_5nZDgbD1Q2wuLhSzNDM4j7g7W4q7",
    project: "formforge-ai",
    state: "ERROR",
    environment: "production",
    created_at: "2026-08-08T00:00:00Z",
    url: null,
    inspector_url: null,
    commit_sha: "abc123",
    commit_ref: "main",
    commit_message: "fix: x",
    error_code: null,
    error_message: null,
    error_step: null,
    error_link: null,
    framework: null,
    ...overrides,
  };
}

function renderWithQueryClient(ui: React.ReactElement) {
  const client = new QueryClient({ defaultOptions: { queries: { retry: false } } });
  return render(<QueryClientProvider client={client}>{ui}</QueryClientProvider>);
}

describe("DeploymentDetail", () => {
  afterEach(() => vi.unstubAllGlobals());

  it("requests /api/deployments/{id}/analysis for a deployment whose state is ERROR", async () => {
    // This is the exact shape KIO's own GET /api/deployments/{id} returns once the backend
    // has mapped Vercel's readyState onto `state` (see DeploymentOut / _to_deployment) - the
    // regression this guards is the frontend gate silently never matching that value.
    const dep = deployment({ state: "ERROR", error_code: "FASTAPI_ENTRYPOINT_NOT_FOUND" });
    const fetchMock = vi.fn(async (input: string | URL | Request) => {
      const url = String(input);
      if (url.includes("/analysis")) {
        return {
          ok: true,
          status: 200,
          json: async () => ({
            status: "done",
            category: "Python",
            summary: "No FastAPI entrypoint found.",
            likely_cause: null,
            confidence: "medium",
            evidence: [],
            source_location: null,
            suggested_action: null,
            related_files: [],
            llm_error: null,
            created_at: "2026-08-08T00:01:00Z",
          }),
        };
      }
      return { ok: true, status: 200, json: async () => dep };
    });
    vi.stubGlobal("fetch", fetchMock);

    renderWithQueryClient(<DeploymentDetail initial={dep} />);

    await waitFor(() => {
      const hitAnalysis = fetchMock.mock.calls.some(([input]) =>
        String(input).includes(`/api/deployments/${dep.id}/analysis`),
      );
      expect(hitAnalysis).toBe(true);
    });
  });

  it("does NOT request /analysis for a READY deployment", async () => {
    const dep = deployment({ state: "READY" });
    const fetchMock = vi.fn(async (_input: string | URL | Request) => ({
      ok: true,
      status: 200,
      json: async () => dep,
    }));
    vi.stubGlobal("fetch", fetchMock);

    renderWithQueryClient(<DeploymentDetail initial={dep} />);

    await waitFor(() => expect(fetchMock).toHaveBeenCalled());
    const hitAnalysis = fetchMock.mock.calls.some(([input]) =>
      String(input).includes("/analysis"),
    );
    expect(hitAnalysis).toBe(false);
  });
});
