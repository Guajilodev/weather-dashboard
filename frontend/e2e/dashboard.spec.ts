import { expect, test, type Page } from "@playwright/test";

/**
 * Dashboard behaviour, driven through a real browser against the composed stack.
 *
 * What is asserted here is deliberately different from the vitest suite: not
 * "does this component render the right string", but "does clicking that
 * button issue the request the backend expects and put the new data on screen".
 * The server-side pagination contract in particular cannot be proven any other
 * way, because it only exists when a browser, nginx, DRF and Postgres agree.
 */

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

test("renders both default cities with real numbers and an honest source badge", async ({
  page,
}) => {
  const errors = collectConsoleErrors(page);
  await page.goto("/");

  await expect(page.getByText("Comparar ciudades")).toBeVisible();
  // Two comparison cards, each with a temperature, a humidity and a wind reading.
  await expect(page.getByText("Temperatura").first()).toBeVisible();
  await expect(page.getByText("Humedad").first()).toBeVisible();
  await expect(page.getByText("Viento").first()).toBeVisible();

  // No API key in this environment, so the only truthful badge is the one that
  // says so -- not one that implies the provider failed.
  await expect(page.getByText("Histórico (sin API key)").first()).toBeVisible();

  await expect(page.getByText("Modo degradado: se sirve el histórico de la base")).toBeVisible();

  expect(errors, `console errors: ${errors.join(" | ")}`).toHaveLength(0);
});

test("numbers use the Spanish decimal separator", async ({ page }) => {
  await page.goto("/");
  await expect(page.getByText("Temperatura").first()).toBeVisible();

  // Anchored to the Statistic title: filtering the card by the text "Temperatura"
  // also matches the chart card, whose segmented control uses the same word.
  const card = page
    .locator(".ant-card")
    .filter({ has: page.locator(".ant-statistic-title", { hasText: "Temperatura" }) })
    .first();
  const text = (await card.innerText()).replace(/\s+/g, " ");

  // "19.9°C" in a Spanish UI reads as twenty thousand; the decimal mark is a comma.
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
  // Two cities selected, so the legend and the rendered paths both have two entries.
  await expect(page.locator(".recharts-line")).toHaveCount(2);
});

test("keeps the city pair in the URL so a reload shows the same comparison", async ({ page }) => {
  await page.goto("/?cities=Madrid,Lima");
  await expect(page.getByText("Madrid").first()).toBeVisible();

  await page.reload();
  await expect(page.getByText("Lima").first()).toBeVisible();
  expect(new URL(page.url()).searchParams.get("cities")).toBe("Madrid,Lima");
});
