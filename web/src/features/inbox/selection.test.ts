import { act, renderHook } from "@testing-library/react";
import { describe, expect, it } from "vitest";
import { useSelection } from "./selection";

describe("useSelection", () => {
  it("counts a thread once and remembers the section it was checked in", () => {
    const { result } = renderHook(() => useSelection());
    act(() => result.current.toggle("t1", "ai-news"));
    act(() => result.current.toggle("t2", "uncategorized"));
    expect(result.current.items).toEqual([
      { threadId: "t1", sectionKey: "ai-news" },
      { threadId: "t2", sectionKey: "uncategorized" },
    ]);
    expect(result.current.has("t1")).toBe(true);
    // unchecking from any copy removes the thread
    act(() => result.current.toggle("t1", "job"));
    expect(result.current.has("t1")).toBe(false);
    expect(result.current.items).toHaveLength(1);
  });

  it("retains only the failed rows, and prunes threads that are gone", () => {
    const { result } = renderHook(() => useSelection());
    act(() => ["a", "b", "c"].forEach((id) => result.current.toggle(id, "s")));
    act(() => result.current.retain(["b", "c"]));
    expect(result.current.items.map((i) => i.threadId)).toEqual(["b", "c"]);
    act(() => result.current.prune((id) => id === "c"));
    expect(result.current.items.map((i) => i.threadId)).toEqual(["c"]);
    act(() => result.current.clear());
    expect(result.current.items).toEqual([]);
  });
});
