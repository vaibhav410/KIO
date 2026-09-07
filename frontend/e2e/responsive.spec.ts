import { expect, test, type Page } from "@playwright/test";

/**
 * Responsiveness audit (NFR-11).
 *
 * A page is responsive here when it never scrolls sideways: on a phone, a tablet or a
 * desktop, the document is no wider than its viewport. When it is, the test names the
 * elements sticking out, so the failure points at the offending markup rather than at a
 * screenshot. Only routes a visitor can reach without signing in are covered - the
 * dashboard sits behind Clerk and needs a session this suite does not create.
 */

const VIEWPORTS = [
  { name: "phone", width: 375, height: 812 },
  { name: "tablet", width: 768, height: 1024 },
  { name: "desktop", width: 1440, height: 900 },
] as const;

const PUBLIC_PAGES = [
  { name: "landing", path: "/" },
  { name: "explorer", path: "/explore" },
  { name: "sign-in", path: "/sign-in" },
  { name: "sign-up", path: "/sign-up" },
] as const;

/** Elements wider than the viewport, described well enough to find in the source. */
async function overflowingElements(page: Page): Promise<string[]> {
  return page.evaluate(() => {
    const limit = document.documentElement.clientWidth;
    const out: string[] = [];
    for (const el of Array.from(document.body.querySelectorAll<HTMLElement>("*"))) {
      const box = el.getBoundingClientRect();
      if (box.width === 0 || box.height === 0) continue;
      // An element that scrolls its own content is doing the right thing, not overflowing.
      const style = getComputedStyle(el);
      if (style.overflowX === "auto" || style.overflowX === "scroll") continue;
      if (box.right > limit + 1 || box.left < -1) {
        const cls = typeof el.className === "string" ? el.className.slice(0, 80) : "";
        out.push(`<${el.tagName.toLowerCase()} class="${cls}"> right=${Math.round(box.right)}`);
      }
    }
    return out.slice(0, 8);
  });
}

for (const vp of VIEWPORTS) {
  for (const target of PUBLIC_PAGES) {
    test(`${target.name} does not scroll sideways on ${vp.name} (${vp.width}px)`, async ({
      page,
    }) => {
      await page.setViewportSize({ width: vp.width, height: vp.height });
      await page.goto(target.path, { waitUntil: "load" });
      // Wait for real content rather than a stopwatch: the dev server compiles a route on
      // first visit, and a fixed delay races that compile.
      await page.waitForFunction(() => document.body.scrollHeight > 400, null, { timeout: 60_000 });
      await page.waitForTimeout(600); // let fonts and the ASCII canvases settle

      const { scrollWidth, clientWidth } = await page.evaluate(() => ({
        scrollWidth: document.documentElement.scrollWidth,
        clientWidth: document.documentElement.clientWidth,
      }));

      const culprits = scrollWidth > clientWidth + 1 ? await overflowingElements(page) : [];
      expect(
        scrollWidth,
        `${target.path} is ${scrollWidth - clientWidth}px too wide at ${vp.width}px.\n` +
          `Widest offenders:\n${culprits.join("\n")}`,
      ).toBeLessThanOrEqual(clientWidth + 1);
    });
  }
}

test("the landing page keeps its primary actions reachable on a phone", async ({ page }) => {
  await page.setViewportSize({ width: 375, height: 812 });
  await page.goto("/", { waitUntil: "domcontentloaded" });

  // Every interactive control must sit inside the viewport, not off its right edge.
  const offscreen = await page.evaluate(() => {
    const limit = document.documentElement.clientWidth;
    return Array.from(document.querySelectorAll<HTMLElement>("a, button"))
      .filter((el) => {
        const b = el.getBoundingClientRect();
        return b.width > 0 && b.height > 0 && (b.left >= limit || b.right > limit + 1);
      })
      .map((el) => `${el.tagName.toLowerCase()}: ${(el.textContent ?? "").trim().slice(0, 40)}`)
      .slice(0, 8);
  });
  expect(offscreen, `controls off the right edge:\n${offscreen.join("\n")}`).toEqual([]);
});

test("the explorer search field and its button fit side by side on a phone", async ({ page }) => {
  await page.setViewportSize({ width: 375, height: 812 });
  await page.goto("/explore", { waitUntil: "domcontentloaded" });

  const input = page.getByLabel("Public GitHub repository URL");
  await expect(input).toBeVisible();
  const box = await input.boundingBox();
  expect(box, "the repository input should be laid out").not.toBeNull();
  expect(box!.width).toBeGreaterThan(140); // still typable next to the Explore button
});
