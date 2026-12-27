// One command for the whole end-to-end run: `npm test` (here, in e2e/).
// It builds the web app when it is missing or older than its sources, picks a free port, makes a random
// sign-in password that lives only in this process's environment, and starts Playwright. Playwright starts
// and stops the app (e2e/serve.py) with its own throwaway Postgres. Extra arguments go to `playwright test`.
import { spawn, spawnSync } from "node:child_process";
import { randomBytes } from "node:crypto";
import { existsSync, readdirSync, statSync } from "node:fs";
import { createServer } from "node:net";
import { dirname, join, resolve } from "node:path";
import { fileURLToPath } from "node:url";

const here = dirname(fileURLToPath(import.meta.url));
const web = resolve(here, "..", "web");

function newestMtime(folder) {
  let newest = 0;
  for (const entry of readdirSync(folder, { withFileTypes: true })) {
    const path = join(folder, entry.name);
    newest = Math.max(newest, entry.isDirectory() ? newestMtime(path) : statSync(path).mtimeMs);
  }
  return newest;
}

function webIsCurrent() {
  const index = join(web, "dist", "index.html");
  if (!existsSync(index)) return false;
  const built = statSync(index).mtimeMs;
  return newestMtime(join(web, "src")) <= built && statSync(join(web, "package.json")).mtimeMs <= built;
}

function freePort() {
  return new Promise((resolvePort, reject) => {
    const server = createServer();
    server.once("error", reject);
    server.listen(0, "127.0.0.1", () => {
      const { port } = server.address();
      server.close(() => resolvePort(port));
    });
  });
}

if (!webIsCurrent()) {
  console.log("Building the web app...");
  const built = spawnSync("npm", ["run", "build"], { cwd: web, stdio: "inherit" });
  if (built.status !== 0) process.exit(built.status ?? 1);
}

const env = {
  ...process.env,
  E2E_PORT: String(await freePort()),
  E2E_GOOGLE_PORT: String(await freePort()),
  E2E_PASSWORD: randomBytes(24).toString("base64url"),
};
delete env.DATABASE_URL; // never an existing database
const playwright = join(here, "node_modules", ".bin", "playwright");
const child = spawn(playwright, ["test", ...process.argv.slice(2)], { cwd: here, env, stdio: "inherit" });
for (const signal of ["SIGINT", "SIGTERM"]) process.on(signal, () => child.kill(signal));
child.on("exit", (code, signal) => process.exit(code ?? (signal ? 1 : 0)));
