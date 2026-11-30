import { expect, test, type Page } from "@playwright/test";

async function openFloatingChat(page: Page) {
  const launcher = page.getByRole("button", { name: /Abrir asistente del clima/i });
  if (await launcher.isVisible()) {
    await launcher.click();
  }
  const composer = page.getByPlaceholder(/Preguntá por el clima guardado/i);
  await expect(composer).toBeVisible();
  return composer;
}

test("sends a message through the floating chat and answers honestly for the agent's configuration", async ({
  page,
}) => {
  const posted = page.waitForResponse(
    (response) =>
      new URL(response.url()).pathname === "/api/chat/messages/" &&
      response.request().method() === "POST",
  );
  await page.goto("/");
  const composer = await openFloatingChat(page);

  await composer.fill("¿Cuál fue la temperatura promedio en Madrid?");
  await page.getByRole("button", { name: /Enviar/ }).click();

  await expect(page.getByText("¿Cuál fue la temperatura promedio en Madrid?").last()).toBeVisible();

  const response = await posted;
  expect(response.status()).toBe(201);
  const status = ((await response.json()) as { run?: { status?: string } }).run?.status ?? "";
  expect(status.length).toBeGreaterThan(0);

  if (status === "not_configured") {
    await expect(
      page.getByText(/Agente sin configurar|asistente todavía no está configurado/i).first(),
    ).toBeVisible();
  } else {
    await expect(page.getByText(/Agente sin configurar/i)).toHaveCount(0);
  }
});

test("disables sending when there is nothing to send", async ({ page }) => {
  await page.goto("/");
  const composer = await openFloatingChat(page);
  const send = page.getByRole("button", { name: /Enviar/ });
  await expect(send).toBeDisabled();

  await composer.fill("hola");
  await expect(send).toBeEnabled();

  await composer.fill("   ");
  await expect(send).toBeDisabled();
});

test("counts down the remaining characters against the backend limit", async ({ page }) => {
  await page.goto("/");
  const composer = await openFloatingChat(page);

  await expect(page.getByText(/2000 caracteres restantes/i)).toBeVisible();
  await composer.fill("x".repeat(1990));
  await expect(page.getByText(/10 caracteres restantes/i)).toBeVisible();
});

test("persists the conversation across a reload", async ({ page }) => {
  await page.goto("/");
  const composer = await openFloatingChat(page);

  await composer.fill("Mostrame los últimos 5 registros de Lima");
  await page.getByRole("button", { name: /Enviar/ }).click();
  await expect(page.getByText(/Mostrame los últimos 5 registros de Lima/).last()).toBeVisible();

  await page.reload();
  await openFloatingChat(page);

  await expect(page.getByText(/Mostrame los últimos 5 registros de Lima/).first()).toBeVisible();
});

test("floating chat stays non-blocking so the dashboard remains interactive", async ({ page }) => {
  await page.goto("/");
  await openFloatingChat(page);

  await expect(page.locator(".ant-modal-mask, .ant-drawer-mask")).toHaveCount(0);
  await expect(page.getByTestId("city-map")).toBeVisible();

  // Dashboard controls outside the floating window remain directly clickable.
  await page.getByRole("button", { name: /Copiar enlace/i }).click();
  await expect(page.locator("#floating-chat-window")).toBeVisible();
});
