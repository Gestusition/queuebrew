import { mkdtempSync } from "node:fs";
import { tmpdir } from "node:os";
import { join, resolve } from "node:path";
import { defineConfig, devices } from "@playwright/test";

const dataDirectory = process.env.QUEUEBREW_E2E_DATA_DIRECTORY ?? mkdtempSync(join(tmpdir(), "queuebrew-e2e-"));
process.env.QUEUEBREW_E2E_DATA_DIRECTORY = dataDirectory;

export const apiURL = "http://127.0.0.1:18080";
export const surfaces = {
  ticket: "http://127.0.0.1:13000",
  staff: "http://127.0.0.1:13001",
  admin: "http://127.0.0.1:13002",
} as const;
const repository = resolve(__dirname, "../..");

function webServer(app: keyof typeof surfaces) {
  const port = new URL(surfaces[app]).port;
  return {
    command: `bunx next dev --port ${port} --hostname 127.0.0.1`,
    cwd: resolve(repository, "apps", app),
    url: `${surfaces[app]}/`,
    reuseExistingServer: false,
    timeout: 180_000,
    env: { API_INTERNAL_URL: apiURL, NEXT_PUBLIC_POLL_INTERVAL_MS: "2000" },
  };
}

export default defineConfig({
  testDir: ".",
  testMatch: "*.spec.ts",
  fullyParallel: false,
  workers: 1,
  retries: 0,
  timeout: 60_000,
  expect: { timeout: 12_000 },
  reporter: process.env.CI ? "github" : "list",
  outputDir: "./test-results",
  globalTeardown: "./teardown.ts",
  use: {
    baseURL: surfaces.admin,
    trace: "retain-on-failure",
    screenshot: "only-on-failure",
  },
  projects: [{ name: "chromium", use: { ...devices["Desktop Chrome"] } }],
  webServer: [
    {
      command: "python -m uvicorn app:app --host 127.0.0.1 --port 18080",
      cwd: resolve(repository, "services/backend"),
      url: `${apiURL}/api/health`,
      reuseExistingServer: false,
      timeout: 120_000,
      env: {
        APP_ENV: "development",
        QUEUEBREW_MODE: "live",
        SQLITE_PATH: join(dataDirectory, "queuebrew.sqlite3"),
        FRONTEND_ORIGIN: surfaces.admin,
        PUSHOVER_APP_TOKEN: "",
        PUSHOVER_USER_KEY: "",
        VAPID_PUBLIC_KEY: "",
        VAPID_PRIVATE_KEY: "",
        GOOGLE_CLIENT_ID: "",
        GOOGLE_CLIENT_SECRET: "",
        GOOGLE_DEVICE_CLIENT_ID: "",
        GOOGLE_DEVICE_CLIENT_SECRET: "",
        AUTH_DEV_LOGIN: "true",
        ADMIN_EMAILS: "admin@queuebrew.test",
        SENSOR_TOKEN: "e2e-sensor-token",
        // Every browser and API sign-in in the suite comes from 127.0.0.1, so leave headroom there.
        RATE_LIMIT_ENABLED: "true",
        RATE_LIMIT_AUTH_PER_MINUTE: "60",
        RATE_LIMIT_TICKET_WRITES_PER_MINUTE: "20",
      },
    },
    webServer("ticket"),
    webServer("staff"),
    webServer("admin"),
  ],
});
