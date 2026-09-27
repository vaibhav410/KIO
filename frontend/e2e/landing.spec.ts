import { expect, test } from "@playwright/test";

/**
 * Landing-page guards.
 *
 * The page offers its call to action in three places - the hero, the sticky header and the
 * closing section - and the header's copy is meant to appear only while neither of the others
 * is on screen. This has regressed twice by hand, so it is checked here: at every scroll
 * position, at most one sign-up (or dashboard) button may be visible.
 */
test("only one call to action is on screen at any scroll position", async ({ page }) => {
  test.setTimeout(180_000);
  await page.setViewportSize({ width: 1280, height: 900 });
  await page.goto("/", { waitUntil: "load" });
  await page.waitForSelector("#get-started", { timeout: 60_000 });
  // Clerk decides signed-in vs signed-out before either CTA exists, so wait for one to be
  // rendered rather than guessing how long that takes.
  await page.waitForFunction(
    () => document.querySelectorAll('a[href="/sign-up"], a[href="/dashboard"]').length > 0,
    null,
    { timeout: 60_000 },
  );
  await page.waitForTimeout(500);

  const visibleCtas = () =>
    page.evaluate(() =>
      Array.from(
        document.querySelectorAll<HTMLElement>('a[href="/sign-up"], a[href="/dashboard"]'),
      )
        .filter((el) => {
          const box = el.getBoundingClientRect();
          return (
            box.width > 0 &&
            getComputedStyle(el).opacity !== "0" &&
            box.top < window.innerHeight &&
            box.bottom > 0
          );
        })
        .map((el) => (el.textContent ?? "").trim().slice(0, 24)),
    );

  const atTop = await visibleCtas();
  expect(atTop, `at the top: ${JSON.stringify(atTop)}`).toHaveLength(1);

  for (const step of [1600, 3000, 3000, 3000, 3000]) {
    await page.mouse.wheel(0, step);
    // The header CTA fades out over 300ms once the closing section is in view. A fixed
    // wait raced that fade under a loaded suite and counted a half-faded button, so poll
    // until the page settles - the requirement is one CTA once it has, not mid-transition.
    const y = await page.evaluate(() => Math.round(window.scrollY));
    await expect
      .poll(async () => (await visibleCtas()).length, {
        message: `more than one call to action near scrollY=${y}`,
        timeout: 5_000,
      })
      .toBeLessThanOrEqual(1);
  }
});

test("every in-page link points at a section that exists", async ({ page }) => {
  await page.goto("/", { waitUntil: "load" });
  await page.waitForSelector("#get-started", { timeout: 60_000 });
  const dead = await page.evaluate(() =>
    Array.from(document.querySelectorAll<HTMLAnchorElement>('a[href^="#"]'))
      .map((a) => a.getAttribute("href") as string)
      .filter((href) => href.length > 1 && !document.querySelector(href)),
  );
  expect([...new Set(dead)], "anchors with no matching section").toEqual([]);
});
