import { defineConfig, devices } from "@playwright/test";

/**
 * Browser tests for the dashboard and the chat panel.
 *
 * These exist because the vitest suite runs in Node with `react-dom/server`: it
 * pins copy, markup and pure logic, but it cannot tell you whether the table
 * actually paginates against the backend, whether the WebSocket status chip
 * lies, or whether the layout survives 360px. Playwright drives a real browser
 * against the running stack, so those questions stop being opinions.
 *
 * The stack is expected to be up at BASE_URL (nginx in the compose project).
 * There is no `webServer` block on purpose: this must run against the same
 * image and the same nginx proxy the deliverable ships, not a dev server that
 * happens to behave similarly.
 */
export default defineConfig({
  testDir: "./e2e",
  fullyParallel: false,
  workers: 1,
  forbidOnly: true,
  retries: 0,
  timeout: 45_000,
  expect: { timeout: 10_000 },
  reporter: [["list"]],
  use: {
    baseURL: process.env.BASE_URL ?? "http://localhost:8080",
    screenshot: "only-on-failure",
    trace: "retain-on-failure",
    viewport: { width: 1440, height: 900 },
    locale: "es-AR",
  },
  projects: [
    {
      name: "firefox",
      use: { ...devices["Desktop Firefox"] },
    },
    {
      name: "chromium",
      use: { ...devices["Desktop Chrome"] },
    },
  ],
});
