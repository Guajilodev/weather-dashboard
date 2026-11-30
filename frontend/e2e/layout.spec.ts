import { expect, test } from "@playwright/test";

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

  expect(metrics.scrollWidth).toBeGreaterThan(metrics.clientWidth);
  expect(["auto", "scroll"]).toContain(metrics.overflowX);
});

test("mobile: floating chat opens without blocking or overflowing and map is visible", async ({ page }) => {
  await page.setViewportSize(MOBILE);
  await page.goto("/");

  await expect(page.getByTestId("city-map")).toBeVisible();
  const launcher = page.getByRole("button", { name: /Abrir asistente del clima/i });
  await expect(launcher).toBeVisible();

  await launcher.click();
  const chatWindow = page.locator("#floating-chat-window");
  await expect(chatWindow).toBeVisible();
  await expect(page.locator(".ant-modal-mask, .ant-drawer-mask")).toHaveCount(0);

  const box = await chatWindow.boundingBox();
  expect(box).toBeTruthy();
  expect(box!.x).toBeGreaterThanOrEqual(0);
  expect(box!.x + box!.width).toBeLessThanOrEqual(MOBILE.width + 1);

  await page.getByRole("button", { name: /Ampliar/i }).click();
  const mainBox = await chatWindow.locator(".chat-main").boundingBox();
  expect(mainBox).toBeTruthy();
  expect(mainBox!.width).toBeGreaterThanOrEqual(260);
});

test("desktop: full dashboard capture", async ({ page }) => {
  await page.setViewportSize(DESKTOP);
  await page.goto("/");
  await expect(page.locator("tbody tr.ant-table-row").first()).toBeVisible();

  await page.screenshot({ path: "/tmp/ui-shots/desktop-1440.png", fullPage: true });
});

test("the sticky header never clips its own content", async ({ page }) => {
  await page.goto("/");
  await expect(page.getByText("Comparar ciudades")).toBeVisible();

  const measure = () =>
    page.evaluate(() => {
      const header = document.querySelector(".app-header") as HTMLElement;
      const title = document.querySelector(".app-title") as HTMLElement;
      return {
        scrollHeight: header.scrollHeight,
        clientHeight: header.clientHeight,
        titleTop: Math.round(title.getBoundingClientRect().top),
      };
    });

  const atTop = await measure();
  expect(atTop.scrollHeight).toBeLessThanOrEqual(atTop.clientHeight + 1);
  expect(atTop.titleTop).toBeGreaterThanOrEqual(0);

  await page.evaluate(() => window.scrollTo(0, 800));
  await page.waitForTimeout(400);
  const scrolled = await measure();
  expect(scrolled.titleTop).toBeGreaterThanOrEqual(0);

  await page.screenshot({
    path: "/tmp/ui-shots/header-sticky.png",
    clip: { x: 0, y: 0, width: 1440, height: 220 },
  });
});

test("the live-feed chip is readable on the dark header", async ({ page }) => {
  await page.goto("/");
  await expect(page.getByText("Conectado")).toBeVisible();

  const ratio = await page.evaluate(() => {
    const text = document.querySelector(".app-header .ant-badge-status-text") as HTMLElement;
    const header = document.querySelector(".app-header") as HTMLElement;
    const toRgb = (value: string) => value.match(/[\d.]+/g)!.slice(0, 3).map(Number);
    const luminance = (rgb: number[]) => {
      const channel = (raw: number) => {
        const v = raw / 255;
        return v <= 0.03928 ? v / 12.92 : ((v + 0.055) / 1.055) ** 2.4;
      };
      return 0.2126 * channel(rgb[0]) + 0.7152 * channel(rgb[1]) + 0.0722 * channel(rgb[2]);
    };
    const foreground = luminance(toRgb(getComputedStyle(text).color));
    const background = luminance(toRgb(getComputedStyle(header).backgroundColor));
    return (Math.max(foreground, background) + 0.05) / (Math.min(foreground, background) + 0.05);
  });

  expect(ratio).toBeGreaterThanOrEqual(4.5);
});
