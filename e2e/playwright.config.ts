// Starter config (owner: WP9). Specs go in e2e/tests/*.spec.ts, helpers in e2e/helpers/.
// Browsers are not installed yet: run `npm run install:browsers` here when WP9 starts.
import { defineConfig, devices } from "@playwright/test";

const PORT = Number(process.env.E2E_PORT ?? 8123);
const PYTHON = process.env.E2E_PYTHON ?? "python";

export default defineConfig({
  testDir: "./tests",
  fullyParallel: false,
  workers: 1, // one app and one database; tests reset state through /api/test/reset
  retries: process.env.CI ? 1 : 0,
  reporter: process.env.CI ? [["github"], ["html", { open: "never" }]] : "list",
  use: { baseURL: `http://127.0.0.1:${PORT}`, trace: "retain-on-failure" },
  projects: [
    { name: "desktop", use: { ...devices["Desktop Chrome"] } },
    { name: "phone-390", use: { ...devices["Desktop Chrome"], viewport: { width: 390, height: 844 }, hasTouch: true } },
  ],
  webServer: {
    // A throwaway Postgres (scripts/test_db.sh), demo mode, test hooks on.
    command: `scripts/test_db.sh ${PYTHON} -m uvicorn app.main:create_app --factory --host 127.0.0.1 --port ${PORT} --no-access-log`,
    cwd: "..",
    url: `http://127.0.0.1:${PORT}/api/health`,
    reuseExistingServer: !process.env.CI,
    env: { GMAIL_MODE: "demo", RUNNER_MODE: "demo", TEST_HOOKS: "1" },
    timeout: 60_000,
  },
});
