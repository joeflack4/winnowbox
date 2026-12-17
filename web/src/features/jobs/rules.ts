/**
 * The Apply to jobs request rules of guide 10.7, checked in the browser for quick feedback. They
 * mirror the server's `validate_job_request`; the server's answer is final.
 */
export const MAX_JOBS = 10;
export const TOO_MANY_JOBS = "At most 10 jobs";
export const CHOOSE_JOBS = "Choose jobs or set a minimum fit";
export const BAD_THRESHOLD = "Minimum fit must be a whole number from 1 to 10";

/** Job names or numbers: split on commas and new lines, spaces collapsed, repeats dropped (ignoring case). */
export function cleanJobs(entries: string | readonly string[]): string[] {
  const parts = typeof entries === "string" ? entries.split(/[,\n\r]+/) : entries.flatMap((entry) => entry.split(/[,\n\r]+/));
  const seen = new Set<string>();
  const jobs: string[] = [];
  for (const part of parts) {
    const name = part.split(/\s+/).filter(Boolean).join(" ");
    if (name && !seen.has(name.toLowerCase())) {
      seen.add(name.toLowerCase());
      jobs.push(name);
    }
  }
  return jobs;
}

export interface ThresholdResult {
  value: number | null;
  problem: string | null;
}

/** The minimum fit as typed: empty is "none", otherwise a whole number from 1 to 10. */
export function parseThreshold(raw: string): ThresholdResult {
  const text = raw.trim();
  if (!text) return { value: null, problem: null };
  if (!/^\d{1,3}$/.test(text)) return { value: null, problem: BAD_THRESHOLD };
  const value = Number(text);
  return value >= 1 && value <= MAX_JOBS ? { value, problem: null } : { value: null, problem: BAD_THRESHOLD };
}

export type JobDecision = { allowed: true; stopAndAsk: boolean } | { allowed: false; message: string };

/**
 * The table of section 10.7. `knownPostings` is how many postings the newest List job postings
 * reply holds, or `null` when the email has none.
 */
export function validateJobRequest(jobs: readonly string[], threshold: number | null, knownPostings: number | null): JobDecision {
  if (jobs.length > 0) return jobs.length > MAX_JOBS ? { allowed: false, message: TOO_MANY_JOBS } : { allowed: true, stopAndAsk: false };
  if (threshold !== null) return { allowed: true, stopAndAsk: false };
  if (knownPostings === null || knownPostings === 0) return { allowed: true, stopAndAsk: true };
  if (knownPostings === 1) return { allowed: true, stopAndAsk: false };
  return { allowed: false, message: CHOOSE_JOBS };
}

export type WhatToRun = { kind: "full" } | { kind: "fit_analysis" } | { kind: "step"; key: string; label: string };

const isNumber = (job: string) => /^\d+$/.test(job);

function listJobs(jobs: readonly string[]): string {
  const shown = jobs.map((job) => (isNumber(job) ? `#${job}` : `“${job}”`));
  if (shown.length <= 2) return shown.join(" and ");
  return `${shown.slice(0, -1).join(", ")} and ${shown.at(-1)}`;
}

/** One plain sentence saying what Start will do. */
export function describeJobRequest(what: WhatToRun, jobs: readonly string[], threshold: number | null, knownPostings: number | null): string {
  const run =
    what.kind === "full"
      ? "the full pipeline"
      : what.kind === "fit_analysis"
        ? "the fit analysis only"
        : `only the step “${what.label}”`;
  let which: string;
  if (jobs.length > 0) {
    which = `for ${jobs.length === 1 ? "job" : "jobs"} ${listJobs(jobs)} in this email`;
    if (threshold !== null) which += `, skipping any that fit below ${threshold} out of 10`;
  } else if (threshold !== null) {
    which = `for up to ${MAX_JOBS} jobs in this email that fit at least ${threshold} out of 10`;
  } else if (knownPostings === 1) {
    which = "for the one job posting in this email";
  } else {
    which = "for the job in this email. If Claude finds several, it will stop and ask you which";
  }
  return `Claude will run ${run} ${which}.`;
}
