// Installs the built Windows installer and drives the installed app against the demo server, through WebView2's
// debugging port. Used only by the "Desktop app" workflow: node windows.mjs <setup.exe> <output folder>.
// Needs playwright-core (PLAYWRIGHT_DIR), the demo server on E2E_PORT and its E2E_PASSWORD.

import assert from "node:assert/strict";
import { execFileSync, spawn } from "node:child_process";
import { existsSync, mkdirSync, readFileSync, readdirSync } from "node:fs";
import { createRequire } from "node:module";
import path from "node:path";
import { fileURLToPath } from "node:url";

const { chromium } = createRequire(path.join(process.env.PLAYWRIGHT_DIR, "package.json"))("playwright-core");
const [installer, out] = process.argv.slice(2);
const address = `http://127.0.0.1:${process.env.E2E_PORT}`;
const installed = path.join(process.env.LOCALAPPDATA, "Winnowbox");
const exe = path.join(installed, "Winnowbox.exe");
const config = path.join(process.env.APPDATA, "app.winnowbox.desktop");
const shortcut = path.join(process.env.APPDATA, "Microsoft/Windows/Start Menu/Programs/Winnowbox.lnk");
const helper = path.join(path.dirname(fileURLToPath(import.meta.url)), "window.ps1");
mkdirSync(out, { recursive: true });

const sleep = (ms) => new Promise((done) => setTimeout(done, ms));

async function until(what, check, seconds = 60) {
  for (const end = Date.now() + seconds * 1000; ; await sleep(250)) {
    const value = await check();
    if (value) return value;
    if (Date.now() > end) throw new Error(`Timed out waiting for ${what}`);
  }
}

const ps = (...args) =>
  execFileSync("powershell", ["-NoProfile", "-ExecutionPolicy", "Bypass", "-File", helper, ...args], { encoding: "utf8" }).trim();

const running = () =>
  execFileSync("tasklist", ["/FI", "IMAGENAME eq Winnowbox.exe", "/NH"], { encoding: "utf8" })
    .split("\n")
    .filter((line) => line.startsWith("Winnowbox.exe")).length;

const launch = () => spawn(exe, [], { detached: true, stdio: "ignore" }).unref();

// Opens WebView2's debugging port for this app, on the CI runner only. (The WEBVIEW2_ADDITIONAL_BROWSER_ARGUMENTS
// variable is ignored here: the runner's processes are elevated.)
function allowDebugging() {
  for (const hive of ["HKLM", "HKCU"]) {
    const key = `${hive}\\Software\\Policies\\Microsoft\\Edge\\WebView2\\AdditionalBrowserArguments`;
    execFileSync("reg", ["add", key, "/v", "Winnowbox.exe", "/t", "REG_SZ", "/d", "--remote-debugging-port=9222", "/f"]);
  }
}

async function start() {
  launch();
  let last;
  try {
    return await until(
      "the app's web view",
      () => chromium.connectOverCDP("http://127.0.0.1:9222", { timeout: 10_000 }).catch((error) => void (last = error)),
    );
  } catch (error) {
    // What the web view was really started with, to tell a refused port from a connection that hangs.
    console.log(String(last));
    console.log(await fetch("http://127.0.0.1:9222/json/list").then((r) => r.text(), (e) => String(e.cause ?? e)));
    console.log(
      execFileSync(
        "powershell",
        ["-NoProfile", "-Command", "Get-CimInstance Win32_Process -Filter \"Name='msedgewebview2.exe'\" | ForEach-Object CommandLine | Select-Object -First 2"],
        { encoding: "utf8" },
      ),
    );
    throw error;
  }
}

const pageAt = (browser, test) =>
  until("a page", () => browser.contexts()[0].pages().find((p) => test(p.url())));
const mainPage = (browser) => pageAt(browser, (url) => url.startsWith(address));
const setupPage = (browser) => pageAt(browser, (url) => url.includes("tauri.localhost"));

async function quit() {
  ps("close");
  await until("the app to quit", () => running() === 0);
}

const step = (name) => console.log(`ok: ${name}`);
let page;

try {
  assert.ok(process.env.CI, "this changes the computer's WebView2 policy and uninstalls the app: CI only");
  allowDebugging();
  execFileSync(installer, ["/S"]);
  await until("the installed app", () => existsSync(exe) && existsSync(shortcut));
  step("installs silently, with a Start menu entry");

  let browser = await start();
  const setup = await setupPage(browser);
  await setup.locator("#address").fill(address);
  await setup.screenshot({ path: path.join(out, "first-run.png") });
  await sleep(1500);
  await setup.locator("#connect").click();
  page = await mainPage(browser);
  step("first run asks for the address and opens it");

  await until("the address screen to close", () => !ps("titles").includes("Winnowbox Address"));
  ps("move");
  await page.getByLabel("Email").fill("owner@example.com");
  await page.getByLabel("Password").fill(process.env.E2E_PASSWORD);
  await sleep(1000);
  await page.getByRole("button", { name: "Sign in" }).click();
  const inbox = page.getByRole("heading", { level: 2, name: /^Uncategorized/ });
  await inbox.waitFor();
  step("signs in to demo mode");

  // The page from the server gets no Tauri command.
  const refused = await page.evaluate(async () => {
    const results = [];
    for (const [command, args] of [["saved_address"], ["save_address", { typed: "https://example.com" }]]) {
      try {
        await window.__TAURI_INTERNALS__.invoke(command, args);
        results.push(`${command} was allowed`);
      } catch {
        results.push("refused");
      }
    }
    return results;
  });
  assert.deepEqual(refused, ["refused", "refused"]);
  step("the web app's window is refused both commands");

  const subject = "Schedule change";
  const row = page.getByRole("listitem").filter({ has: page.getByRole("checkbox", { name: `Select ${subject}`, exact: true }) });
  const opener = row.getByRole("button", { name: subject, exact: true });
  await opener.click();
  await row.getByRole("list", { name: "Messages, oldest first" }).waitFor();
  await sleep(2000);
  await page.screenshot({ path: path.join(out, "open-email.png") });
  await opener.click();
  await row.getByRole("button", { name: "Archive", exact: true }).click();
  await row.waitFor({ state: "detached" });
  await sleep(2000);
  step("opens and archives an email");

  // A real click and key press, as a person would: the shortcut has to work while the page has the keyboard.
  await page.evaluate(() => {
    window.keysSeen = [];
    addEventListener("keydown", (event) => window.keysSeen.push(event.key), true);
  });
  console.log(ps("click"));
  ps("keys", "x");
  await until("a typed key to reach the page", () => page.evaluate(() => window.keysSeen.includes("x")), 10);
  ps("keys", "^,");
  const again = await setupPage(browser).catch(async (error) => {
    console.log("keys the page saw:", await page.evaluate(() => window.keysSeen), "windows:", ps("titles"));
    throw error;
  });
  await until("the saved address to be filled in", async () => (await again.locator("#address").inputValue()) === address);
  await sleep(2000);
  step("Ctrl+, opens the address screen");
  await again.locator("#connect").click();
  await until("the address screen to close", () => !ps("titles").includes("Winnowbox Address"));

  launch();
  await sleep(4000);
  assert.equal(running(), 1);
  step("starting it again keeps one app running");

  const before = ps("size");
  await quit();
  await sleep(1000);
  browser = await start();
  page = await mainPage(browser);
  await page.getByRole("heading", { level: 2, name: /^Uncategorized/ }).waitFor();
  await sleep(2000);
  assert.equal(ps("size"), before);
  await page.screenshot({ path: path.join(out, "after-restart.png") });
  step("after a restart: still signed in, window where it was left");

  assert.equal(readFileSync(path.join(config, "address.txt"), "utf8"), `${address}/`);
  assert.deepEqual(readdirSync(config).sort(), [".window-state.json", "address.txt"]);
  step("the app's own folder holds the address and the window's place");

  await quit();
  execFileSync(path.join(installed, "uninstall.exe"), ["/S"]);
  await until("the uninstall", () => !existsSync(exe) && !existsSync(shortcut));
  step("uninstalls");
} catch (error) {
  console.error(error);
  await page?.screenshot({ path: path.join(out, "failure.png") }).catch(() => {});
  process.exitCode = 1;
} finally {
  if (running()) execFileSync("taskkill", ["/F", "/IM", "Winnowbox.exe"]);
  process.exit();
}
