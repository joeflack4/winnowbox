import { describe, expect, it } from "vitest";
import { isValidAddress, parseAddresses } from "./recipients";

describe("parseAddresses", () => {
  it("splits on commas, semicolons, spaces and new lines", () => {
    expect(parseAddresses("a@example.com, b@example.com;c@example.com\nd@example.com e@example.com").valid).toEqual([
      "a@example.com",
      "b@example.com",
      "c@example.com",
      "d@example.com",
      "e@example.com",
    ]);
  });

  it("takes the address from Name <address>", () => {
    expect(parseAddresses('Maya Chen <maya@example.com>, "Sam, Ortiz" <sam@example.com>').valid).toEqual(["maya@example.com", "sam@example.com"]);
  });

  it("separates the bad entries and drops repeats ignoring case", () => {
    const parsed = parseAddresses("a@example.com, nope, A@Example.com, @example.com, b@@example.com");
    expect(parsed.valid).toEqual(["a@example.com"]);
    expect(parsed.invalid).toEqual(["nope", "@example.com", "b@@example.com"]);
  });

  it("rejects addresses that are too long or have no dot in the domain", () => {
    expect(isValidAddress("a@localhost")).toBe(false);
    expect(isValidAddress(`${"a".repeat(320)}@example.com`)).toBe(false);
    expect(isValidAddress("a@example.com")).toBe(true);
  });
});
