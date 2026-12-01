import { defineConfig, devices } from "@playwright/test";

/**
 * E2E tests.
 *
 * Default (mocked): starts the Vite dev server and serves every /api/v1 call from
 * e2e/support/mockApi.ts, so no backend, database or Celery is needed.
 *
 * Live: set E2E_BASE_URL (and E2E_<ROLE>_EMAIL / E2E_<ROLE>_PASSWORD) to run the
 * @live specs against a real deployment, e.g. a staging environment.
 */
const liveUrl = process.env.E2E_BASE_URL;
const PORT = 5179;

export default defineConfig({
  testDir: "./e2e",
  timeout: 45_000,
  expect: { timeout: 15_000 },
  fullyParallel: true,
  forbidOnly: !!process.env.CI,
  retries: process.env.CI ? 1 : 0,
  reporter: [
    ["list"],
    ["html", { outputFolder: "e2e-report", open: "never" }],
    ["junit", { outputFile: "e2e-report/junit.xml" }],
  ],
  use: {
    baseURL: liveUrl ?? `http://localhost:${PORT}`,
    headless: true,
    trace: "retain-on-failure",
    screenshot: "only-on-failure",
    video: "retain-on-failure",
  },
  projects: [
    {
      name: liveUrl ? "live" : "mocked",
      use: { ...devices["Desktop Chrome"] },
      grep: liveUrl ? /@live/ : undefined,
      grepInvert: liveUrl ? undefined : /@live/,
    },
  ],
  // Mocked runs serve a production build (stable timings); E2E_DEV=1 uses the dev server instead.
  webServer: liveUrl
    ? undefined
    : {
        command: process.env.E2E_DEV
          ? `npx vite --port ${PORT} --strictPort`
          : `npx vite build && npx vite preview --port ${PORT} --strictPort`,
        url: `http://localhost:${PORT}/login`,
        reuseExistingServer: !process.env.CI,
        timeout: 120_000,
      },
});
