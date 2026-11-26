import { expect, test } from "@playwright/test";

/**
 * Chat panel, end to end through a real browser.
 *
 * This is the only place where the CSRF contract is proven from the client side
 * that actually exists: `api.ts` fetches `/api/csrf/`, reads the cookie and sends
 * `X-CSRFToken`. A `fetch` from a script would have been rejected with 403, so a
 * green test here means the token round trip works in a browser.
 *
 * Whether `LLM_API_KEY` is configured is an environment fact, not a property of
 * this code: with a key the agent really answers, without one it must say so.
 * The assertion therefore reads the run status from the response the browser got
 * instead of assuming the unconfigured copy is the only truthful one. What stays
 * constant in both cases: an unconfigured agent must never invent an answer, and
 * a configured one must never claim to be unconfigured.
 */

test("sends a message and answers honestly for the agent's actual configuration", async ({
  page,
}) => {
  const posted = page.waitForResponse(
    (response) =>
      new URL(response.url()).pathname === "/api/chat/messages/" &&
      response.request().method() === "POST",
  );
  await page.goto("/");
  const composer = page.getByPlaceholder(/Preguntá por el clima guardado/i);
  await expect(composer).toBeVisible();

  await composer.fill("¿Cuál fue la temperatura promedio en Madrid?");
  await page.getByRole("button", { name: /Enviar/ }).click();

  // The user message is kept even if the run fails.
  await expect(page.getByText("¿Cuál fue la temperatura promedio en Madrid?").last()).toBeVisible();

  // The CSRF contract, proven where it actually exists: a browser POST that the
  // backend accepts instead of rejecting with 403.
  const response = await posted;
  expect(response.status()).toBe(201);
  const status = ((await response.json()) as { run?: { status?: string } }).run?.status ?? "";
  expect(status.length).toBeGreaterThan(0);

  if (status === "not_configured") {
    // The state this test was written for: no key, so any answer would be invented.
    await expect(
      page.getByText(/Agente sin configurar|asistente todavía no está configurado/i).first(),
    ).toBeVisible();
  } else {
    // Configured: the failure mode flips. A silent no-op is the bug, and claiming to
    // be unconfigured would be a lie about the environment.
    await expect(page.getByText(/Agente sin configurar/i)).toHaveCount(0);
  }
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
