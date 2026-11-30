import { expect, test, type Page } from "@playwright/test";

import type { DashboardData, ObservationSource } from "../src/lib/types";

function collectConsoleErrors(page: Page): string[] {
  const errors: string[] = [];
  page.on("console", (message) => {
    if (message.type() === "error") {
      errors.push(message.text());
    }
  });
  page.on("pageerror", (error) => errors.push(`pageerror: ${error.message}`));
  return errors;
}

function badgeLabel(source: ObservationSource, providerConfigured: boolean): string {
  if (source === "live") {
    return "En vivo";
  }
  if (source === "cache") {
    return "Caché";
  }
  return providerConfigured ? "Histórico (sin conexión)" : "Histórico";
}

test("renders both default cities with real numbers and an honest source badge", async ({
  page,
}) => {
  const errors = collectConsoleErrors(page);

  const dashboard = page.waitForResponse(
    (response) =>
      new URL(response.url()).pathname === "/api/dashboard-data/" && response.ok(),
  );
  await page.goto("/");
  const payload = (await (await dashboard).json()) as DashboardData;
  expect(payload.cities.some((city) => city.current)).toBe(true);

  await expect(page.getByText("Comparar ciudades")).toBeVisible();
  await expect(page.getByText("Temperatura").first()).toBeVisible();
  await expect(page.getByText("Humedad").first()).toBeVisible();
  await expect(page.getByText("Viento").first()).toBeVisible();

  for (const city of payload.cities) {
    if (!city.current) {
      continue;
    }
    const expected = badgeLabel(city.current.source, payload.provider_configured);
    const card = page
      .locator(".ant-card")
      .filter({ has: page.locator(".ant-card-head-title", { hasText: city.city }) });
    await expect(card.locator(".ant-tag", { hasText: expected })).toBeVisible();
  }

  const banner = page.getByText("Mostrando datos guardados");
  if (payload.degraded) {
    await expect(banner).toBeVisible();
  } else {
    await expect(banner).toHaveCount(0);
  }

  expect(errors, `console errors: ${errors.join(" | ")}`).toHaveLength(0);
});

test("numbers use the Spanish decimal separator", async ({ page }) => {
  await page.goto("/");
  await expect(page.getByText("Temperatura").first()).toBeVisible();

  const card = page
    .locator(".ant-card")
    .filter({ has: page.locator(".ant-statistic-title", { hasText: "Temperatura" }) })
    .first();
  const text = (await card.innerText()).replace(/\s+/g, " ");

  expect(text).not.toMatch(/\d+\.\d+°C/);
  expect(text).toMatch(/\d+,\d+°C/);
});

test("paginates the history table on the server, not in the browser", async ({ page }) => {
  await page.goto("/");
  const firstRowBefore = page.locator("tbody tr.ant-table-row").first();
  await expect(firstRowBefore).toBeVisible();
  const idBefore = (await firstRowBefore.innerText()).split("\t")[0] ?? "";

  const request = page.waitForRequest((req) => req.url().includes("page=2"));
  await page.locator(".ant-pagination-item-2").click();
  await request;

  await expect
    .poll(async () => (await page.locator("tbody tr.ant-table-row").first().innerText()).split("\t")[0])
    .not.toBe(idBefore);
});

test("filters the table by city and sends the filter to the backend", async ({ page }) => {
  await page.goto("/");
  await expect(page.locator("tbody tr.ant-table-row").first()).toBeVisible();

  await page.getByText("Todas las ciudades").click();
  const request = page.waitForRequest((req) => /[?&]city=/.test(req.url()));
  await page.locator(".ant-select-item-option", { hasText: "Madrid" }).first().click();
  await request;

  await expect.poll(async () => {
    const rows = await page.locator("tbody tr.ant-table-row").allInnerTexts();
    return rows.length > 0 && rows.every((row) => row.includes("Madrid"));
  }).toBe(true);
});

test("the CSV export link carries the active filters", async ({ page }) => {
  await page.goto("/");
  const exportLink = page.getByRole("link", { name: /Exportar CSV/ });
  await expect(exportLink).toHaveAttribute("href", /\/api\/weather\/export\//);

  await page.getByText("Todas las ciudades").click();
  await page.locator(".ant-select-item-option", { hasText: "Lima" }).first().click();

  await expect(exportLink).toHaveAttribute("href", /city=Lima/);
});

test("draws the comparison chart with one line per city", async ({ page }) => {
  await page.goto("/");

  const chart = page.locator(".recharts-responsive-container");
  await expect(chart).toBeVisible();
  await expect(page.locator(".recharts-line")).toHaveCount(2);
});

test("keeps the city pair in the URL so a reload shows the same comparison", async ({ page }) => {
  await page.goto("/?cities=Madrid,Lima");
  await expect(page.getByText("Madrid").first()).toBeVisible();

  await page.reload();
  await expect(page.getByText("Lima").first()).toBeVisible();
  expect(new URL(page.url()).searchParams.get("cities")).toBe("Madrid,Lima");
});
