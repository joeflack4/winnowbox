// End-to-end tests (WP9). Run them with `npm test` in this folder: run.mjs builds the web app if needed, picks a
// free port and a random sign-in password (kept in the environment only), and starts this config.
// Playwright starts the real app (serve.py: uvicorn, demo mailbox, demo runner, test hooks, a throwaway Postgres)
// and stops it afterwards. One server and one database, so tests run one at a time and reset state first.
import { existsSync, readdirSync, readFileSync } from "node:fs";
import { dirname, resolve } from "node:path";
import { fileURLToPath } from "node:url";
import { defineConfig, devices } from "@playwright/test";

const PORT = Number(process.env.E2E_PORT);
if (!PORT || !process.env.E2E_PASSWORD) {
  throw new Error("Run the tests with `npm test` in e2e/ (it sets E2E_PORT, E2E_GOOGLE_PORT and E2E_PASSWORD).");
}
const venvPython = resolve(dirname(fileURLToPath(import.meta.url)), "..", ".venv", "bin", "python");
const PYTHON = process.env.E2E_PYTHON ?? (existsSync(venvPython) ? venvPython : "python");
const CI = !!process.env.CI;

// `npm test` runs the smoke tests listed in smoke-tests.json (desktop profile, plus one on the phone profile).
// `npm run test:all` (TEST_ALL=1) runs every test on both profiles. Naming a file, --grep or --project runs what
// you named, from everything.
const here = dirname(fileURLToPath(import.meta.url));
const cliArgs = process.argv.slice(2).filter((arg) => arg !== "test");
const asksForTests = cliArgs.some((arg) => !arg.startsWith("-") || /^(-g|--grep|--project|--list|--last-failed)/.test(arg));
const runAll = ["1", "true", "yes"].includes((process.env.TEST_ALL ?? "").toLowerCase()) || asksForTests;
const smoke: Record<string, string[]> = JSON.parse(readFileSync(resolve(here, "smoke-tests.json"), "utf8"));
const escape = (text: string) => text.replace(/[.*+?^${}()|[\]\\]/g, "\\$&");
const smokeGrep = (profile: string) => new RegExp((smoke[profile] ?? []).map(escape).join("|"));
if (!runAll) {
  const sources = readdirSync(resolve(here, "tests"))
    .map((file) => readFileSync(resolve(here, "tests", file), "utf8"))
    .join("\n");
  // titles built from a template (`tapping ${where} opens...`) match as patterns
  const templates = [...sources.matchAll(/`([^`\n]*\$\{[^`\n]*)`/g)].map(
    (m) => new RegExp(m[1]!.split(/\$\{[^}]*\}/).map(escape).join(".+")),
  );
  const exists = (title: string) => sources.includes(title) || templates.some((re) => re.test(title));
  const stale = ["desktop", "phone-390"].flatMap((profile) => smoke[profile] ?? []).filter((title) => !exists(title));
  if (stale.length > 0) throw new Error(`e2e/smoke-tests.json lists tests that do not exist: ${stale.join("; ")}`);
}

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
    {
      name: "desktop",
      use: { ...devices["Desktop Chrome"], viewport: { width: 1280, height: 800 } },
      grep: runAll ? undefined : smokeGrep("desktop"),
    },
    {
      name: "phone-390",
      grep: runAll ? undefined : smokeGrep("phone-390"),
      use: { ...devices["Desktop Chrome"], viewport: { width: 390, height: 844 }, isMobile: true, hasTouch: true },
    },
  ],
  webServer: {
    command: `${PYTHON} e2e/serve.py`,
    cwd: "..",
    url: `http://127.0.0.1:${PORT}/api/health`,
    reuseExistingServer: false, // never an existing server or database
    gracefulShutdown: { signal: "SIGTERM", timeout: 10_000 },
    env: { E2E_PORT: String(PORT), E2E_GOOGLE_PORT: process.env.E2E_GOOGLE_PORT ?? "", E2E_PASSWORD: process.env.E2E_PASSWORD },
    stdout: "ignore",
    stderr: "pipe",
    timeout: 90_000,
  },
});
