import { existsSync, readFileSync } from "node:fs";
import { fileURLToPath, URL } from "node:url";
import tailwindcss from "@tailwindcss/vite";
import react from "@vitejs/plugin-react";
import { defineConfig } from "vitest/config";

// `npm test` runs the smoke files listed in smoke-tests.json. `npm run test:all` (TEST_ALL=1) runs every test file,
// and so does asking for a particular file or name filter (`npm test -- src/features/jobs`).
const ALL_TESTS = ["src/**/*.test.{ts,tsx}"];
const asksForFiles = process.argv.slice(2).some((arg) => !arg.startsWith("-") && arg !== "run" && arg !== "watch");
const runAll = ["1", "true", "yes"].includes((process.env.TEST_ALL ?? "").toLowerCase()) || asksForFiles;
const smokeFiles: string[] = JSON.parse(readFileSync(new URL("./smoke-tests.json", import.meta.url), "utf8")).files;
const missing = smokeFiles.filter((file) => !existsSync(fileURLToPath(new URL(file, import.meta.url))));
if (!runAll && missing.length > 0) throw new Error(`smoke-tests.json lists files that do not exist: ${missing.join(", ")}`);

export default defineConfig({
  plugins: [react(), tailwindcss()],
  resolve: { alias: { "@": fileURLToPath(new URL("./src", import.meta.url)) } },
  server: {
    port: 5173,
    // The API runs on 8000 in development (uvicorn app.main:create_app --factory).
    proxy: { "/api": { target: "http://127.0.0.1:8000", changeOrigin: false } },
  },
  build: { outDir: "dist", sourcemap: false },
  test: {
    environment: "jsdom",
    setupFiles: ["./src/test/setup.ts"],
    include: runAll ? ALL_TESTS : smokeFiles,
    css: false,
    restoreMocks: true,
  },
});
