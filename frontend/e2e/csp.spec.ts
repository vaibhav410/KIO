import { expect, test } from "@playwright/test";

/**
 * Content Security Policy.
 *
 * A CSP fails in the worst possible way: the page still loads, but a third-party script is
 * silently blocked, so sign-in quietly stops working. Every origin in the policy was measured
 * in Report-Only mode rather than guessed, and this test keeps it honest - it fails if the
 * browser blocks anything, and also if the pieces the policy could break stop rendering.
 */

type CspWindow = Window & { __cspViolations?: string[] };

const PAGES = ["/", "/explore", "/sign-in", "/sign-up"] as const;

test("the policy blocks nothing the app actually needs", async ({ page }) => {
  test.setTimeout(240_000);

  await page.addInitScript(() => {
    const w = window as CspWindow;
    w.__cspViolations = [];
    document.addEventListener("securitypolicyviolation", (e) => {
      w.__cspViolations?.push(`${e.effectiveDirective} <- ${e.blockedURI}`);
    });
  });

  const violations: string[] = [];
  for (const path of PAGES) {
    await page.goto(path, { waitUntil: "domcontentloaded" });
    await page.waitForTimeout(5000); // Clerk and the client components load after hydration
    const found = await page.evaluate(() => (window as CspWindow).__cspViolations ?? []);
    for (const v of [...new Set(found)]) violations.push(`${path}: ${v}`);
  }
  expect(violations, `the CSP blocked these:\n${violations.join("\n")}`).toEqual([]);
});

// CI builds with this fake key (decodes to the non-existent host "clerk.example.com") purely so
// `next build` can prerender pages - there is no live Clerk instance behind it. Asking the
// widget to actually render here would just time out waiting on a host that serves nothing.
// The CSP-correctness this test cares about - script-src/frame-src not dropping Clerk's own
// origin - is already covered by the violation check above; this second test only adds value
// once a real Clerk publishable key (a real Clerk dev/test instance) is wired into CI.
const PLACEHOLDER_CLERK_KEY = "pk_test_Y2xlcmsuZXhhbXBsZS5jb20k";

test("Clerk still renders with the policy enforced", async ({ page }) => {
  test.skip(
    process.env.NEXT_PUBLIC_CLERK_PUBLISHABLE_KEY === PLACEHOLDER_CLERK_KEY,
    "no live Clerk instance behind the CI build key - see comment above",
  );
  test.setTimeout(120_000);
  await page.goto("/sign-in", { waitUntil: "domcontentloaded" });
  // Clerk's script comes from its own origin; if script-src ever drops it, this is what breaks.
  await expect(
    page.locator(".cl-rootBox, input[name='identifier']").first(),
  ).toBeVisible({ timeout: 60_000 });
});
