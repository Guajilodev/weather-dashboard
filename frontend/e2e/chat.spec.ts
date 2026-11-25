import { expect, test } from "@playwright/test";

/**
 * Chat panel, end to end through a real browser.
 *
 * This is the only place where the CSRF contract is proven from the client side
 * that actually exists: `api.ts` fetches `/api/csrf/`, reads the cookie and sends
 * `X-CSRFToken`. A `fetch` from a script would have been rejected with 403, so a
 * green test here means the token round trip works in a browser.
 *
 * `LLM_API_KEY` is not configured, so the assistant must answer with the
 * `not_configured` copy. That is the state to assert: an unconfigured agent that
 * invents an answer is the failure this test exists to catch.
 */

test("sends a message and gets the honest unconfigured reply", async ({ page }) => {
  await page.goto("/");
  const composer = page.getByPlaceholder(/Preguntá por el clima guardado/i);
  await expect(composer).toBeVisible();

  await composer.fill("¿Cuál fue la temperatura promedio en Madrid?");
  await page.getByRole("button", { name: /Enviar/ }).click();

  // The user message is kept even if the run fails.
  await expect(page.getByText("¿Cuál fue la temperatura promedio en Madrid?").last()).toBeVisible();

  // And the answer says the agent is not configured instead of making something up.
  await expect(page.getByText(/Agente sin configurar|asistente todavía no está configurado/i).first()).toBeVisible();
});

test("disables sending when there is nothing to send", async ({ page }) => {
  await page.goto("/");
  const send = page.getByRole("button", { name: /Enviar/ });
  await expect(send).toBeDisabled();

  const composer = page.getByPlaceholder(/Preguntá por el clima guardado/i);
  await composer.fill("hola");
  await expect(send).toBeEnabled();

  await composer.fill("   ");
  await expect(send).toBeDisabled();
});

test("counts down the remaining characters against the backend limit", async ({ page }) => {
  await page.goto("/");
  const composer = page.getByPlaceholder(/Preguntá por el clima guardado/i);

  await expect(page.getByText(/2000 caracteres restantes/i)).toBeVisible();
  await composer.fill("x".repeat(1990));
  await expect(page.getByText(/10 caracteres restantes/i)).toBeVisible();
});

test("persists the conversation across a reload", async ({ page }) => {
  await page.goto("/");
  const composer = page.getByPlaceholder(/Preguntá por el clima guardado/i);

  await composer.fill("Mostrame los últimos 5 registros de Lima");
  await page.getByRole("button", { name: /Enviar/ }).click();
  await expect(page.getByText(/Mostrame los últimos 5 registros de Lima/).last()).toBeVisible();

  await page.reload();

  // History lives in Postgres, so it must come back without any client state.
  await expect(page.getByText(/Mostrame los últimos 5 registros de Lima/).first()).toBeVisible();
});
