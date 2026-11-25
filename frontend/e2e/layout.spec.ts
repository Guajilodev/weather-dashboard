import { expect, test } from "@playwright/test";

/**
 * Layout checks at the widths that break dashboards: a 360px phone and a 1440px
 * desktop. These are the assertions the SSR suite cannot make -- it has no
 * viewport -- and the reason this file exists is exactly that gap.
 *
 * Each test also writes a screenshot to /tmp/ui-shots so the capture can be read
 * and reviewed by a human (or an agent that can read images) rather than trusted
 * from a passing assertion.
 */

const MOBILE = { width: 360, height: 800 };
const DESKTOP = { width: 1440, height: 900 };

test("mobile: nothing overflows horizontally", async ({ page }) => {
  await page.setViewportSize(MOBILE);
  await page.goto("/");
  await expect(page.getByText("Comparar ciudades")).toBeVisible();

  const overflow = await page.evaluate(() => {
    const root = document.documentElement;
    const sections = [...document.querySelectorAll(".app-header, .ant-card")];
    return {
      scrollWidth: root.scrollWidth,
      clientWidth: root.clientWidth,
      // Only top-level sections are measured. Walking every element would flag the
      // history table, which is intentionally 760px wide inside its own
      // horizontally scrollable box -- that is the fix, not the bug.
      widestSection: sections
        .map((node) => Math.round(node.getBoundingClientRect().right))
        .reduce((max, right) => Math.max(max, right), 0),
    };
  });

  expect(overflow.scrollWidth).toBeLessThanOrEqual(overflow.clientWidth + 1);
  expect(overflow.widestSection).toBeLessThanOrEqual(MOBILE.width + 1);

  await page.screenshot({ path: "/tmp/ui-shots/mobile-360.png", fullPage: true });
});

test("mobile: the table scrolls inside its card instead of clipping silently", async ({ page }) => {
  await page.setViewportSize(MOBILE);
  await page.goto("/");
  await expect(page.locator("tbody tr.ant-table-row").first()).toBeVisible();

  const container = page.locator(".ant-table-content").first();
  const metrics = await container.evaluate((node) => ({
    scrollWidth: node.scrollWidth,
    clientWidth: node.clientWidth,
    overflowX: getComputedStyle(node).overflowX,
  }));

  // The table is wider than a phone on purpose; what matters is that the width
  // is reachable by scrolling rather than cut off with no way to see the rest.
  expect(metrics.scrollWidth).toBeGreaterThan(metrics.clientWidth);
  expect(["auto", "scroll"]).toContain(metrics.overflowX);
});

test("mobile: the chat panel stacks below the dashboard", async ({ page }) => {
  await page.setViewportSize(MOBILE);
  await page.goto("/");

  const chart = page.locator(".recharts-responsive-container");
  const chat = page.getByText("Asistente del clima");
  await expect(chart).toBeVisible();
  await expect(chat).toBeVisible();

  const chartBox = await chart.boundingBox();
  const chatBox = await chat.boundingBox();
  expect(chartBox && chatBox).toBeTruthy();
  expect(chatBox!.y).toBeGreaterThan(chartBox!.y);
});

test("desktop: full dashboard capture", async ({ page }) => {
  await page.setViewportSize(DESKTOP);
  await page.goto("/");
  await expect(page.locator("tbody tr.ant-table-row").first()).toBeVisible();

  await page.screenshot({ path: "/tmp/ui-shots/desktop-1440.png", fullPage: true });
});
