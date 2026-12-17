import { describe, expect, it } from "vitest";
import { cleanJobs, describeJobRequest, parseThreshold, validateJobRequest } from "./rules";

const eleven = Array.from({ length: 11 }, (_, index) => String(index + 1));
const ten = eleven.slice(0, 10);

describe("validateJobRequest (the table of guide 10.7)", () => {
  it.each([
    ["jobs given, 1", ["2"], null, null, true],
    ["jobs given, 10, several known", ten, null, 5, true],
    ["jobs given with a threshold", ["2"], 7, 3, true],
    ["more than 10 jobs", eleven, null, null, false],
    ["more than 10 jobs, with a threshold", eleven, 5, 2, false],
    ["no jobs, threshold, many known", [], 6, 5, true],
    ["no jobs, threshold, unknown", [], 1, null, true],
    ["no jobs, no threshold, exactly one known", [], null, 1, true],
    ["no jobs, no threshold, several known", [], null, 2, false],
    ["no jobs, no threshold, unknown", [], null, null, true],
    ["no jobs, no threshold, an empty known list", [], null, 0, true],
  ] as const)("%s", (_name, jobs, threshold, known, allowed) => {
    expect(validateJobRequest(jobs, threshold, known).allowed).toBe(allowed);
  });

  it("uses the server's wording for the two refusals", () => {
    expect(validateJobRequest(eleven, null, null)).toEqual({ allowed: false, message: "At most 10 jobs" });
    expect(validateJobRequest([], null, 3)).toEqual({ allowed: false, message: "Choose jobs or set a minimum fit" });
  });

  it("asks the agent to stop and ask only when it knows nothing", () => {
    expect(validateJobRequest([], null, null)).toEqual({ allowed: true, stopAndAsk: true });
    expect(validateJobRequest([], null, 1)).toEqual({ allowed: true, stopAndAsk: false });
    expect(validateJobRequest(["a"], null, null)).toEqual({ allowed: true, stopAndAsk: false });
  });
});

describe("cleanJobs", () => {
  it("splits on commas and new lines, collapses spaces, drops blanks and repeats ignoring case", () => {
    expect(cleanJobs(" 2 ,3,, Acme   Engineer\nacme engineer, 2 ")).toEqual(["2", "3", "Acme Engineer"]);
    expect(cleanJobs(["1", "2, 3", "1"])).toEqual(["1", "2", "3"]);
    expect(cleanJobs("")).toEqual([]);
  });
});

describe("parseThreshold", () => {
  it.each(["1", "5", "10", " 7 "])("accepts %s", (raw) => expect(parseThreshold(raw).problem).toBeNull());
  it("treats empty as none", () => expect(parseThreshold("  ")).toEqual({ value: null, problem: null }));
  it.each(["0", "11", "-1", "2.5", "abc", "1e1", "99999"])("refuses %s", (raw) => {
    expect(parseThreshold(raw).problem).toBe("Minimum fit must be a whole number from 1 to 10");
  });
});

describe("describeJobRequest", () => {
  const full = { kind: "full" } as const;
  it("says what will happen in each case", () => {
    expect(describeJobRequest(full, ["2", "3"], null, null)).toBe("Claude will run the full pipeline for jobs #2 and #3 in this email.");
    expect(describeJobRequest(full, ["Acme"], 7, null)).toBe("Claude will run the full pipeline for job “Acme” in this email, skipping any that fit below 7 out of 10.");
    expect(describeJobRequest({ kind: "fit_analysis" }, [], 8, 4)).toBe("Claude will run the fit analysis only for up to 10 jobs in this email that fit at least 8 out of 10.");
    expect(describeJobRequest({ kind: "step", key: "k", label: "Demo plans" }, [], null, 1)).toBe(
      "Claude will run only the step “Demo plans” for the one job posting in this email.",
    );
    expect(describeJobRequest(full, [], null, null)).toMatch(/If Claude finds several, it will stop and ask you which\.$/);
    expect(describeJobRequest(full, ["1", "2", "3"], null, null)).toContain("#1, #2 and #3");
  });
});
