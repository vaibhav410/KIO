import { expect, test } from "@playwright/test";

/**
 * Mobile layout of the signed-in pages.
 *
 * The dashboard is behind Clerk, so no browser test could reach it - which is how a phone
 * ended up showing action buttons sitting on top of repository details, pull request titles
 * crushed to "feat(co...", and a repository <select> 662px wide dragging the whole page into
 * sideways scrolling. `/dev-preview` mounts those same components with fixture props inside
 * the real shell, so their layout is measurable without a session.
 *
 * Fixtures use deliberately long names and paths; short happy-path strings hide this class
 * of bug entirely.
 */

const WIDTHS = [
  { name: "phone", width: 375, height: 812 },
  { name: "large phone", width: 414, height: 896 },
  { name: "tablet", width: 768, height: 1024 },
] as const;

for (const vp of WIDTHS) {
  test(`the signed-in pages fit a ${vp.name} (${vp.width}px)`, async ({ page }) => {
    test.setTimeout(120_000);
    await page.setViewportSize({ width: vp.width, height: vp.height });
    const response = await page.goto("/dev-preview", { waitUntil: "domcontentloaded" });
    expect(
      response?.status(),
      "/dev-preview must be served for this suite (set ENABLE_DEV_PREVIEW=1 for a production build)",
    ).toBe(200);
    await page.waitForSelector('[data-preview="reports-page"]', { timeout: 60_000 });
    await page.waitForTimeout(800);

    const offenders = await page.evaluate(() => {
      const limit = document.documentElement.clientWidth;
      const out: string[] = [];
      /** Something an ancestor clips or scrolls is contained, not overflowing the page. */
      const contained = (el: HTMLElement) => {
        for (let n: HTMLElement | null = el; n && n !== document.body; n = n.parentElement) {
          const x = getComputedStyle(n).overflowX;
          if (x === "hidden" || x === "clip" || x === "auto" || x === "scroll") return true;
        }
        return false;
      };
      for (const el of Array.from(document.body.querySelectorAll<HTMLElement>("*"))) {
        const box = el.getBoundingClientRect();
        if (box.width === 0 || box.height === 0) continue;
        if (contained(el)) continue;
        if (box.right > limit + 1 || box.left < -1) {
          const section = el.closest("[data-preview]")?.getAttribute("data-preview") ?? "shell";
          const cls = typeof el.className === "string" ? el.className.slice(0, 60) : "";
          out.push(`[${section}] <${el.tagName.toLowerCase()}> right=${Math.round(box.right)} .${cls}`);
        }
      }
      return out.slice(0, 10);
    });

    const { scrollWidth, clientWidth } = await page.evaluate(() => ({
      scrollWidth: document.documentElement.scrollWidth,
      clientWidth: document.documentElement.clientWidth,
    }));

    expect(offenders, `elements wider than the viewport:\n${offenders.join("\n")}`).toEqual([]);
    expect(scrollWidth, "the page must not scroll sideways").toBeLessThanOrEqual(clientWidth + 1);
  });
}

test("a pull request title stays readable on a phone", async ({ page }) => {
  await page.setViewportSize({ width: 375, height: 812 });
  await page.goto("/dev-preview", { waitUntil: "domcontentloaded" });
  await page.waitForSelector('[data-preview="reports-page"]', { timeout: 60_000 });
  await page.waitForTimeout(800);

  // It collapsed to about 60px next to the badge and the Re-review button.
  const title = page.locator('[data-preview="pulls-page"] li a').first();
  const box = await title.boundingBox();
  expect(box, "the first pull request row should render").not.toBeNull();
  expect(box!.width).toBeGreaterThan(180);
});

test("repository actions do not sit on top of the repository details", async ({ page }) => {
  await page.setViewportSize({ width: 375, height: 812 });
  await page.goto("/dev-preview", { waitUntil: "domcontentloaded" });
  await page.waitForSelector('[data-preview="reports-page"]', { timeout: 60_000 });
  await page.waitForTimeout(800);

  const overlapping = await page.evaluate(() => {
    const row = document.querySelector('[data-preview="repos-page"] li');
    if (!row) return "no repository row rendered";
    const details = row.querySelector("div");
    const actions = row.lastElementChild;
    if (!details || !actions || details === actions) return "unexpected row structure";
    const a = details.getBoundingClientRect();
    const b = actions.getBoundingClientRect();
    const overlaps = a.right > b.left + 1 && a.left < b.right - 1 && a.bottom > b.top + 1 && a.top < b.bottom - 1;
    return overlaps ? `details ${JSON.stringify(a)} overlaps actions ${JSON.stringify(b)}` : null;
  });
  expect(overlapping).toBeNull();
});
