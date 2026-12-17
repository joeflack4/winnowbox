import { describe, expect, it } from "vitest";
import type { Action } from "@/api/models";
import { buttonCapacity, splitRowButtons } from "./rowlayout";

const action = (key: string, forced = false): Action => ({ id: key, key, label: key, forced }) as unknown as Action;
const names = (list: readonly Action[]) => list.map((a) => a.key);

const none = [action("a1"), action("a2"), action("a3"), action("a4"), action("a5"), action("a6")];
const classify = [action("classify", true), ...none];

describe("splitRowButtons", () => {
  it("with 5 places: Move, Label, Archive and the first two actions (the always-first one leads)", () => {
    const split = splitRowButtons(5, none);
    expect(split).toMatchObject({ fixed: ["move", "label", "archive"], hiddenFixed: [] });
    expect(names(split.actions)).toEqual(["a1", "a2"]);
    expect(names(splitRowButtons(5, classify).actions)).toEqual(["classify", "a1"]);
  });

  // The same strict cut in every kind of section: with or without an always-first action, and with no actions at all.
  it.each([
    ["a section with an always-first action", classify],
    ["a section with no always-first action", none],
    ["a section with only one action", [action("only")]],
    ["a section with no actions", []],
  ] as const)("cuts %s from the right, for every setting from 1 to 10", (_name, list) => {
    for (let total = 1; total <= 10; total += 1) {
      const split = splitRowButtons(total, list);
      const shown = [...split.fixed, ...names(split.actions)];
      const all = ["move", "label", "archive", ...names(list)];
      expect(shown).toEqual(all.slice(0, total)); // exactly the first N of the sequence
      expect(split.hiddenFixed).toEqual(["move", "label", "archive"].slice(Math.min(total, 3)));
      expect(split.fixed.concat(split.hiddenFixed)).toEqual(["move", "label", "archive"]);
    }
  });

  it.each([
    [1, ["move"], []],
    [2, ["move", "label"], []],
    [3, ["move", "label", "archive"], []], // no actions at all, not even the always-first one
    [4, ["move", "label", "archive"], ["classify"]],
    [5, ["move", "label", "archive"], ["classify", "a1"]],
    [10, ["move", "label", "archive"], ["classify", "a1", "a2", "a3", "a4", "a5", "a6"]],
  ] as const)("with %i places in a section with Classify", (total, fixed, shown) => {
    const split = splitRowButtons(total, classify);
    expect(split.fixed).toEqual(fixed);
    expect(names(split.actions)).toEqual(shown);
  });

  it("clamps silly totals", () => {
    expect(splitRowButtons(0, none).fixed).toEqual(["move"]);
    expect(splitRowButtons(99, none).fixed).toHaveLength(3);
    expect(names(splitRowButtons(99, none).actions)).toHaveLength(6);
  });
});

describe("buttonCapacity", () => {
  it("fits everything on wide windows and fewer on a phone", () => {
    expect(buttonCapacity(1280)).toBe(10);
    expect(buttonCapacity(640)).toBe(10);
    expect(buttonCapacity(390)).toBe(7); // Move, Label, Archive and four actions, then the ellipsis
    expect(buttonCapacity(360)).toBe(6);
    expect(buttonCapacity(100)).toBe(1);
  });
});
