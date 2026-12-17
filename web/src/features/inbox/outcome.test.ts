import { describe, expect, it } from "vitest";
import type { Action } from "@/api/models";
import { outcomeWords } from "./runs";

const classify = { action_id: null, skill: "classify-emails" };
const other = { action_id: null, skill: "organize-hierarchy" };
const outcome = (applied: number, failed: number, skipped: number) => ({ applied, failed, skipped });

describe("outcomeWords", () => {
  it("says no label fitted, and points at the Classification page", () => {
    expect(outcomeWords({ ...classify, outcome: outcome(0, 0, 1) }, undefined)).toEqual({
      text: "No label fitted 1 email. It stays in Uncategorized.",
      linkToRules: true,
    });
    expect(outcomeWords({ ...classify, outcome: outcome(0, 0, 3) }, undefined)?.text).toBe("No label fitted 3 emails. They stay in Uncategorized.");
  });
  it("words mixed results plainly", () => {
    expect(outcomeWords({ ...classify, outcome: outcome(5, 0, 2) }, undefined)).toEqual({ text: "5 labelled, 2 had no fitting label.", linkToRules: true });
    expect(outcomeWords({ ...classify, outcome: outcome(4, 0, 0) }, undefined)).toEqual({ text: "4 labelled.", linkToRules: false });
    expect(outcomeWords({ ...classify, outcome: outcome(1, 2, 0) }, undefined)?.text).toBe("1 labelled. 2 could not be labelled.");
  });
  it("knows a classify run by its action too", () => {
    const actions = [{ id: "a1", handler: "classify_all" } as Action];
    expect(outcomeWords({ action_id: "a1", skill: null, outcome: outcome(0, 0, 1) }, actions)?.linkToRules).toBe(true);
  });
  it("uses plain words for other runs", () => {
    expect(outcomeWords({ ...other, outcome: outcome(2, 0, 0) }, undefined)?.text).toBe("Done for 2 emails.");
    expect(outcomeWords({ ...other, outcome: outcome(1, 1, 1) }, undefined)?.text).toBe("Done for 1 email. 1 email was skipped. 1 email could not be done.");
    expect(outcomeWords({ ...other, outcome: outcome(0, 0, 0) }, undefined)?.text).toBe("Nothing to do.");
    expect(outcomeWords({ ...other, outcome: null }, undefined)).toBeNull();
  });
});
