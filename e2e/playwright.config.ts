// End-to-end tests (WP9). Run them with `npm test` in this folder: run.mjs builds the web app if needed, picks a
// free port and a random sign-in password (kept in the environment only), and starts this config.
// Playwright starts the real app (serve.py: uvicorn, demo mailbox, demo runner, test hooks, a throwaway Postgres)
// and stops it afterwards. One server and one database, so tests run one at a time and reset state first.
import { existsSync } from "node:fs";
import { dirname, resolve } from "node:path";
import { fileURLToPath } from "node:url";
import { defineConfig, devices } from "@playwright/test";

const PORT = Number(process.env.E2E_PORT);
if (!PORT || !process.env.E2E_PASSWORD) {
  throw new Error("Run the tests with `npm test` in e2e/ (it sets E2E_PORT and E2E_PASSWORD).");
}
const venvPython = resolve(dirname(fileURLToPath(import.meta.url)), "..", ".venv", "bin", "python");
const PYTHON = process.env.E2E_PYTHON ?? (existsSync(venvPython) ? venvPython : "python");
const CI = !!process.env.CI;

export default defineConfig({
  testDir: "./tests",
  outputDir: "./test-results", // traces and screenshots of failures; git-ignored
  fullyParallel: false,
  workers: 1,
  retries: 0, // a retry would hide a flaky test; the suite must pass three runs in a row
  forbidOnly: CI,
  // The screenshot specs only run on request: `npm run screenshots`.
  grep: process.env.E2E_SCREENSHOTS ? /@screenshots/ : undefined,
  grepInvert: process.env.E2E_SCREENSHOTS ? undefined : /@screenshots/,
  timeout: 30_000,
  expect: { timeout: 7_000 },
  reporter: CI ? [["github"], ["list"], ["html", { open: "never", outputFolder: "playwright-report" }]] : "list",
  use: {
    baseURL: `http://127.0.0.1:${PORT}`,
    trace: "retain-on-failure",
    screenshot: "only-on-failure",
    video: "off",
    colorScheme: "dark",
    reducedMotion: "reduce",
  },
  projects: [
    { name: "desktop", use: { ...devices["Desktop Chrome"], viewport: { width: 1280, height: 800 } } },
    {
      name: "phone-390",
      use: { ...devices["Desktop Chrome"], viewport: { width: 390, height: 844 }, isMobile: true, hasTouch: true },
    },
  ],
  webServer: {
    command: `${PYTHON} e2e/serve.py`,
    cwd: "..",
    url: `http://127.0.0.1:${PORT}/api/health`,
    reuseExistingServer: false, // never an existing server or database
    gracefulShutdown: { signal: "SIGTERM", timeout: 10_000 },
    env: { E2E_PORT: String(PORT), E2E_PASSWORD: process.env.E2E_PASSWORD },
    stdout: "ignore",
    stderr: "pipe",
    timeout: 90_000,
  },
});
