import { describe, expect, it } from "vitest";
import { labelNameProblem, mergeOrder, moveItem } from "./reorder";

describe("moveItem", () => {
  it("moves an item up and down", () => {
    expect(moveItem(["a", "b", "c"], 2, -1)).toEqual(["a", "c", "b"]);
    expect(moveItem(["a", "b", "c"], 0, 1)).toEqual(["b", "a", "c"]);
  });
  it("leaves the order alone at the ends", () => {
    expect(moveItem(["a", "b"], 0, -1)).toEqual(["a", "b"]);
    expect(moveItem(["a", "b"], 1, 1)).toEqual(["a", "b"]);
  });
});

describe("mergeOrder", () => {
  it("keeps the saved order, drops gone labels and puts new ones last", () => {
    expect(mergeOrder(["b", "gone", "a"], ["a", "b", "z", "c"])).toEqual(["b", "a", "c", "z"]);
  });
  it("ignores repeated saved names", () => {
    expect(mergeOrder(["a", "a"], ["a"])).toEqual(["a"]);
  });
});

describe("labelNameProblem", () => {
  const existing = ["News", "Jobs"];
  it("accepts a good name", () => expect(labelNameProblem("  Receipts ", existing, "?")).toBeNull());
  it("rejects empty, long, AI-prefixed and duplicate names", () => {
    expect(labelNameProblem("  ", existing, "?")).toMatch(/Type a name/);
    expect(labelNameProblem("x".repeat(101), existing, "?")).toMatch(/100/);
    expect(labelNameProblem("?mine", existing, "?")).toMatch(/can't start with \?/);
    expect(labelNameProblem("news", existing, "?")).toMatch(/already exists/);
  });
  it("lets a rename keep its own name in another case", () => expect(labelNameProblem("news", existing, "?", "News")).toBeNull());
});
