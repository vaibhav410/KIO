import { expect, type Page, test } from "@playwright/test";

/**
 * Slack and Vercel connector cards (ADR-0015), mounted on /dev-preview with the backend
 * mocked at the network layer - so the real components, real fetches and real states are
 * exercised without a Clerk session or a live Slack / Vercel account.
 */

const SECRET_LOOKING = /xoxb-|xapp-|hooks\.slack\.com\/services|vercel_token|client_secret/i;

async function mockBackend(page: Page) {
  await page.route("**/api/connections/slack/resources", (r) =>
    r.fulfill({
      json: {
        items: [
          { id: "C001", name: "#kio-reports", detail: "member" },
          { id: "C002", name: "#random", detail: null },
        ],
      },
    }),
  );
  await page.route("**/api/connections/vercel/resources", (r) =>
    r.fulfill({ json: { items: [{ id: "prj_kio", name: "kio", detail: "nextjs" }] } }),
  );
  await page.route("**/api/connections/vercel/status", (r) =>
    r.fulfill({
      json: {
        project_name: "kio",
        production: {
          state: "READY",
          environment: "production",
          created_at: new Date(Date.now() - 120_000).toISOString(),
          url: "https://kio-prod.vercel.app",
          inspector_url: "https://vercel.com/x/dpl",
          commit_sha: "1737608fab",
          commit_ref: "main",
          commit_message: "feat: connectors",
        },
        latest: null,
      },
    }),
  );
  await page.route("**/api/connections/slack/authorize", (r) =>
    r.fulfill({ json: { authorize_url: "/sign-in?from=slack-oauth-mock" } }),
  );
  // Anything else under /api stays offline, as it is for the rest of the preview suite.
  await page.route("**/api/**", (r) => r.fallback());
}

async function openIntegrations(page: Page) {
  const res = await page.goto("/dev-preview", { waitUntil: "domcontentloaded" });
  expect(res?.status()).toBe(200);
  await page.getByRole("heading", { name: "Slack" }).first().waitFor({ timeout: 60_000 });
}

test("Connect Slack asks the backend for the URL and goes there", async ({ page }) => {
  test.setTimeout(120_000);
  await mockBackend(page);
  await openIntegrations(page);
  const button = page.getByRole("button", { name: "Connect Slack" }).first();
  await button.scrollIntoViewIfNeeded();
  await Promise.all([page.waitForURL(/slack-oauth-mock/, { timeout: 30_000 }), button.click()]);
});

test("a connected Slack shows its workspace and a channel picker - never a credential", async ({
  page,
}) => {
  test.setTimeout(120_000);
  await mockBackend(page);
  await openIntegrations(page);
  // /dev-preview shows every state at once: the first Slack picker is the "pending" card
  // (nothing chosen yet); the second is the connected one with #kio-reports picked.
  const picker = page.locator("#slack-channel").nth(1);
  await picker.waitFor({ timeout: 30_000 });
  await expect(picker.locator("option")).toHaveCount(3); // placeholder + two channels
  await expect(picker).toHaveValue("C001");
  await expect(page.getByText("Workspace").first()).toBeVisible();
  const text = await page.locator("main").innerText();
  expect(text).not.toMatch(SECRET_LOOKING);
});

test("a connected Vercel shows production status and a deployment link", async ({ page }) => {
  test.setTimeout(120_000);
  await mockBackend(page);
  await openIntegrations(page);
  await expect(page.getByText("Ready", { exact: true }).first()).toBeVisible({ timeout: 30_000 });
  const link = page.getByRole("link", { name: "View deployment" }).first();
  await expect(link).toHaveAttribute("href", "https://kio-prod.vercel.app");
  await expect(link).toHaveAttribute("target", "_blank");
});

test("a revoked connection asks for a reconnect", async ({ page }) => {
  test.setTimeout(120_000);
  await mockBackend(page);
  await openIntegrations(page);
  await expect(page.getByText("Reconnect needed").first()).toBeVisible();
  await expect(page.getByRole("button", { name: "Reconnect Slack" }).first()).toBeVisible();
});

for (const width of [375, 768, 1440]) {
  test(`integration cards fit ${width}px without sideways scrolling`, async ({ page }) => {
    test.setTimeout(120_000);
    await page.setViewportSize({ width, height: 900 });
    await mockBackend(page);
    await openIntegrations(page);
    await page.waitForTimeout(800);
    const overflow = await page.evaluate(
      () => document.documentElement.scrollWidth - document.documentElement.clientWidth,
    );
    expect(overflow).toBeLessThanOrEqual(0);
  });
}
