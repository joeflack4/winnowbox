import { describe, expect, it } from "vitest";
import { senderName } from "./format";

describe("senderName", () => {
  it.each([
    ["Ben <ben@example.com>", "Ben"],
    ['"Ben Smith" <ben@example.com>', "Ben Smith"],
    ["  Ben   <ben@example.com> ", "Ben"],
    ["<ben@example.com>", "ben@example.com"],
    ["ben@example.com", "ben@example.com"],
    ["", ""],
    ["Smith, Ben <ben@example.com>", "Smith, Ben"],
  ])("%j shows as %j", (sender, shown) => {
    expect(senderName(sender)).toBe(shown);
  });
});
