// Shared by every Vitest file (owner: WP0). Starts MSW so a test that makes an
// unmocked request fails loudly instead of reaching a network.
import "@testing-library/jest-dom/vitest";
import { cleanup } from "@testing-library/react";
import { afterAll, afterEach, beforeAll, expect } from "vitest";
import * as axeMatchers from "vitest-axe/matchers";
import { server } from "@/mocks/server";

expect.extend(axeMatchers);

// axe asks jsdom for a canvas, which it does not implement; answering null silences the warning.
HTMLCanvasElement.prototype.getContext = () => null;

beforeAll(() => server.listen({ onUnhandledFrame: "error" }));
afterEach(() => {
  cleanup();
  server.resetHandlers();
});
afterAll(() => server.close());
