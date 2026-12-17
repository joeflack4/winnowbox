import { describe, expect, it } from "vitest";
import { safeTarget } from "./safe-target";

describe("safeTarget", () => {
  it.each([
    ["/settings", "/settings"],
    ["/classification?x=1", "/classification?x=1"],
    ["/", "/"],
    ["/login", "/"],
    ["/login?x=1", "/"],
    ["//evil.example.com", "/"],
    ["/\\evil.example.com", "/"],
    ["https://evil.example.com/", "/"],
    ["javascript:alert(1)", "/"],
    ["settings", "/"],
    ["/a\nb", "/"],
    ["", "/"],
    [undefined, "/"],
    [42, "/"],
  ])("%j -> %j", (from, expected) => {
    expect(safeTarget(from)).toBe(expected);
  });
});
