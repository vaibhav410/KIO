import { afterEach, describe, expect, it, vi } from "vitest";

import { ApiError, apiRequest } from "./api";

function mockFetch(status: number, body: unknown, ok = status < 400) {
  const fn = vi.fn((_input: string, _init?: RequestInit) =>
    Promise.resolve({ ok, status, json: async () => body }),
  );
  vi.stubGlobal("fetch", fn);
  return fn;
}

describe("apiRequest", () => {
  afterEach(() => vi.unstubAllGlobals());

  it("sends the bearer token and parses JSON", async () => {
    const fetchMock = mockFetch(200, { hello: "world" });
    const result = await apiRequest<{ hello: string }>("/api/me", { token: "tok" });
    expect(result.hello).toBe("world");
    const init = fetchMock.mock.calls[0]?.[1];
    expect((init?.headers as Record<string, string>).Authorization).toBe("Bearer tok");
    expect(init?.cache).toBe("no-store");
  });

  it("maps the backend error envelope to ApiError", async () => {
    mockFetch(409, { error: { code: "github_not_connected", message: "Connect GitHub" } });
    await expect(apiRequest("/api/repos/available")).rejects.toMatchObject({
      status: 409,
      code: "github_not_connected",
      message: "Connect GitHub",
    });
  });

  it("flags 503 as unavailable even without a JSON body", async () => {
    vi.stubGlobal(
      "fetch",
      vi.fn(async () => ({ ok: false, status: 503, json: async () => { throw new Error("html"); } })),
    );
    const err = (await apiRequest("/healthz").catch((e) => e)) as ApiError;
    expect(err).toBeInstanceOf(ApiError);
    expect(err.isUnavailable).toBe(true);
    expect(err.code).toBe("dependency_unavailable");
  });

  it("wraps network failures", async () => {
    vi.stubGlobal("fetch", vi.fn(async () => { throw new TypeError("Failed to fetch"); }));
    await expect(apiRequest("/api/me")).rejects.toMatchObject({ status: 0, code: "network_error" });
  });

  it("returns undefined for 204", async () => {
    mockFetch(204, null);
    await expect(apiRequest("/api/auth/github", { method: "DELETE" })).resolves.toBeUndefined();
  });
});
