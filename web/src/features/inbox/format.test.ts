import { describe, expect, it } from "vitest";
import { senderName, senderView } from "./format";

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

describe("senderView", () => {
  const owner = "Dana <dana@example.com>";
  it("shows the sender when someone else wrote last, and when the kind is missing", () => {
    expect(senderView({ sender: "Ben <ben@example.com>", sender_kind: "other" })).toEqual({
      text: "Ben",
      full: "Ben <ben@example.com>",
    });
    expect(senderView({ sender: "Ben <ben@example.com>" }).text).toBe("Ben");
  });
  it("shows You and the newest other sender when the owner answered last", () => {
    expect(senderView({ sender: owner, sender_kind: "you_and", counterpart: "Cara <cara@example.com>" })).toEqual({
      text: "You, Cara",
      full: "You, Cara <cara@example.com>",
    });
  });
  it("shows To and the first recipient when nobody else wrote", () => {
    expect(senderView({ sender: owner, sender_kind: "to", counterpart: "cara@example.com" })).toEqual({
      text: "To cara@example.com",
      full: "To cara@example.com",
    });
  });
  it("shows only You for notes to self, and never the owner's own name", () => {
    expect(senderView({ sender: owner, sender_kind: "you", counterpart: null })).toEqual({ text: "You", full: "You" });
    expect(senderView({ sender: owner, sender_kind: "to", counterpart: null }).text).toBe("You");
  });
});
