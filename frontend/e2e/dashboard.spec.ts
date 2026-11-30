import { expect, test, type Page } from "@playwright/test";

import type { DashboardData, ObservationSource } from "../src/lib/types";

function collectConsoleErrors(page: Page): string[] {
  const errors: string[] = [];
  // Ruido conocido de terceros: antd usa findDOMNode bajo StrictMode; y bajo
  // StrictMode el doble-mount cierra el handshake WebSocket — Firefox lo loguea
  // como error aunque el hook reconecta por diseño. El collector debe quedar
  // estricto para errores de nuestra app.
  const IGNORED = /findDOMNode|can\u2019t establish a connection to the server at ws:|interrupted while the page was loading/;
  page.on("console", (message) => {
    if (message.type() === "error" && !IGNORED.test(message.text())) {
      errors.push(message.text());
    }
  });
  page.on("pageerror", (error) => errors.push(`pageerror: ${error.message}`));
  return errors;
}

function badgeLabel(source: ObservationSource): string {
  if (source === "live") {
    return "En vivo";
  }
  if (source === "cache") {
    return "Caché";
  }
  return "Histórico (sin conexión)";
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
    const expected = badgeLabel(city.current.source);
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

  // The default page holds ten rows, and the newest reading of each page is the
  // last column: two pages never share it while the sort stays descending.
  await expect(page.locator("tbody tr.ant-table-row")).toHaveCount(10);
  const stampBefore = (await firstRowBefore.innerText()).split("\t").pop() ?? "";

  const request = page.waitForRequest((req) => req.url().includes("page=2"));
  await page.locator(".ant-pagination-item-2").click();
  await request;

  await expect
    .poll(async () =>
      (await page.locator("tbody tr.ant-table-row").first().innerText()).split("\t").pop(),
    )
    .not.toBe(stampBefore);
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

test("segments the chart so each question has its own view", async ({ page }) => {
  await page.goto("/");

  const chart = page.locator(".recharts-responsive-container");
  await expect(chart).toBeVisible();

  await expect(page.getByText("Barras", { exact: true })).toBeVisible();
  await expect(page.getByText("Evolución", { exact: true })).toBeVisible();
  await expect(page.getByText("Pronóstico", { exact: true })).toBeVisible();

  await expect(page.getByText("Valor actual por ciudad")).toBeVisible();
  await expect(page.locator(".recharts-bar")).not.toHaveCount(0);

  await page.getByText("Evolución", { exact: true }).click();
  await expect(page.getByText(/intervalos de \d/)).toBeVisible();
  await expect(page.locator(".recharts-line")).not.toHaveCount(0);

  await page.getByText("Pronóstico", { exact: true }).click();
  await expect(page.getByText(/unidad: °C/)).toBeVisible();
});

test("keeps the city pair in the URL so a reload shows the same comparison", async ({ page }) => {
  await page.goto("/?cities=Madrid,Lima");
  await expect(page.getByText("Madrid").first()).toBeVisible();

  await page.reload();
  await expect(page.getByText("Lima").first()).toBeVisible();
  expect(new URL(page.url()).searchParams.get("cities")).toBe("Madrid,Lima");
});

test("the Pronóstico view draws one contiguous line per city with a forecast", async ({
  page,
}) => {
  const dashboard = page.waitForResponse(
    (response) => new URL(response.url()).pathname === "/api/dashboard-data/" && response.ok(),
  );
  await page.goto("/");
  const payload = (await (await dashboard).json()) as DashboardData;
  const drawable = payload.cities.filter((city) => city.forecast.length > 1).length;
  expect(drawable).toBeGreaterThan(0);

  await page.getByText("Pronóstico", { exact: true }).click();
  const curves = page.locator(".recharts-line-curve");
  await expect(curves).toHaveCount(drawable);
  for (const curve of await curves.all()) {
    const d = (await curve.getAttribute("d")) ?? "";
    // Monotone curves chain cubic/quadratic segments; one lone point never renders.
    expect(d.match(/[CLSQ]/g)?.length ?? 0).toBeGreaterThanOrEqual(2);
  }
});
