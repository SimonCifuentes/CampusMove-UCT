import { defineConfig, devices } from "@playwright/test";

const baseURL = process.env.UCT_E2E_BASE_URL || "http://127.0.0.1:3100";
const apiURL = process.env.UCT_E2E_API_INTERNAL_URL || "http://127.0.0.1:8100";

export default defineConfig({
  testDir: "./e2e",
  outputDir: "./test-results",
  fullyParallel: false,
  retries: 0,
  reporter: [["list"], ["html", { outputFolder: "playwright-report", open: "never" }]],
  use: {
    ...devices["Desktop Chrome"],
    baseURL,
    trace: "retain-on-failure",
    screenshot: "only-on-failure",
  },
  webServer: {
    command: "npx next start --hostname 127.0.0.1 --port 3100",
    url: baseURL,
    reuseExistingServer: false,
    timeout: 120_000,
    env: {
      API_INTERNAL_URL: apiURL,
      APP_ORIGIN: baseURL,
    },
  },
});
