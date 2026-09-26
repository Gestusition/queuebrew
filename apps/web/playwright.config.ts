import { mkdtempSync } from "node:fs";
import { tmpdir } from "node:os";
import { join, resolve } from "node:path";
import { defineConfig, devices } from "@playwright/test";

const dataDirectory = process.env.QUEUEBREW_E2E_DATA_DIRECTORY ?? mkdtempSync(join(tmpdir(), "queuebrew-e2e-"));
process.env.QUEUEBREW_E2E_DATA_DIRECTORY = dataDirectory;

const apiURL = "http://127.0.0.1:18080";
const webURL = "http://127.0.0.1:13000";

export default defineConfig({
  testDir: "./e2e",
  fullyParallel: false,
  workers: 1,
  retries: 0,
  timeout: 45_000,
  expect: { timeout: 12_000 },
  reporter: process.env.CI ? "github" : "list",
  outputDir: "./test-results",
  globalTeardown: "./e2e/teardown.ts",
  use: {
    baseURL: webURL,
    trace: "retain-on-failure",
    screenshot: "only-on-failure",
  },
  projects: [{ name: "chromium", use: { ...devices["Desktop Chrome"] } }],
  webServer: [
    {
      command: "python -m uvicorn app:app --host 127.0.0.1 --port 18080",
      cwd: resolve(__dirname, "../../services/backend"),
      url: `${apiURL}/api/health`,
      reuseExistingServer: false,
      timeout: 120_000,
      env: {
        APP_ENV: "development",
        SQLITE_PATH: join(dataDirectory, "queuebrew.sqlite3"),
        SENSOR_API_KEY: "e2e-sensor-key",
        STAFF_API_KEY: "e2e-staff-key",
        FRONTEND_ORIGIN: webURL,
        PUSHOVER_APP_TOKEN: "",
        PUSHOVER_USER_KEY: "",
        VAPID_PUBLIC_KEY: "",
        VAPID_PRIVATE_KEY: "",
      },
    },
    {
      command: "bun run dev --port 13000 --hostname 127.0.0.1",
      cwd: __dirname,
      url: `${webURL}/ticket`,
      reuseExistingServer: false,
      timeout: 120_000,
      env: { NEXT_PUBLIC_API_URL: apiURL },
    },
  ],
});
