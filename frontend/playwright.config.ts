import { defineConfig, devices } from "@playwright/test";

export default defineConfig({
  testDir: "./tests/e2e",
  outputDir: "../test-results/browser",
  timeout: 30_000,
  expect: { timeout: 10_000 },
  forbidOnly: Boolean(process.env.CI),
  retries: process.env.CI ? 1 : 0,
  workers: 1,
  reporter: [
    ["list"],
    ["junit", { outputFile: "../test-results/browser.xml" }],
    ["html", { outputFolder: "../test-results/playwright-report", open: "never" }],
  ],
  use: {
    ...devices["Desktop Chrome"],
    locale: "ru-RU",
    timezoneId: "Europe/Moscow",
    reducedMotion: "reduce",
    trace: "retain-on-failure",
    screenshot: "only-on-failure",
  },
  projects: [
    {
      name: "demo",
      testIgnore: "**/*.sql.spec.ts",
      use: { baseURL: process.env.E2E_BASE_URL },
    },
    {
      name: "postgres",
      testMatch: "**/*.sql.spec.ts",
      use: { baseURL: process.env.E2E_SQL_BASE_URL },
    },
  ],
});
