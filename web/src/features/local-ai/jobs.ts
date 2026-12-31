import type { QueryClient } from "@tanstack/react-query";
import { useSyncExternalStore } from "react";
import { api, ApiError } from "@/api/client";
import { addActiveRuns, applyInboxPatch, nextSeq, setActiveRuns } from "@/api/inbox-cache";
import { queryKeys } from "@/api/keys";
import type { FreshStartRun, Inbox, RunsStarted } from "@/api/models";
import type { components } from "@/api/types";
import { answerGeneration, whenForgotten } from "@/features/skills/held";
import { askModel, LocalAiError, problemWords, type LocalProblem } from "./client";
import { forgetLocalKey, getLocalConfig, getLocalKey } from "./config";

export type LocalJob = components["schemas"]["LocalJob"];
type LocalResult = components["schemas"]["LocalResult"];

/** How often the server is told that the model is still at work. A job ends after five minutes of silence. */
const ALIVE_MS = 60_000;

export interface Activity {
  id: string;
  /** How many emails the model has in front of it. */
  emails: number;
  /** Set when it ended without an answer. */
  problem: string | null;
}

let activities: readonly Activity[] = [];
const listeners = new Set<() => void>();
const controllers = new Map<string, AbortController>();

function show(id: string, patch: Partial<Activity> | null): void {
  if (patch === null) activities = activities.filter((a) => a.id !== id);
  else if (activities.some((a) => a.id === id)) activities = activities.map((a) => (a.id === id ? { ...a, ...patch } : a));
  else activities = [...activities, { id, emails: 1, problem: null, ...patch }];
  listeners.forEach((listener) => listener());
}

export const useActivities = () =>
  useSyncExternalStore(
    (listener) => {
      listeners.add(listener);
      return () => void listeners.delete(listener);
    },
    () => activities,
  );

export const dismiss = (id: string) => show(id, null);
/** Show why nothing was started, on the card that has the way to the setup. */
export const sayCannot = (words: string) => show("setup", { problem: words });
export const cancelJob = (id: string) => controllers.get(id)?.abort();

/** Sign-out, or somebody else is here now: stop asking, and forget the local server's key. */
export function dropLocalJobs(): void {
  controllers.forEach((controller) => controller.abort());
  controllers.clear();
  activities = [];
  listeners.forEach((listener) => listener());
  forgetLocalKey();
}
whenForgotten(dropLocalJobs);

const tell = (id: string, what: "alive" | "answer" | "cancel", body?: object, keepalive?: boolean) =>
  api.post<LocalResult>(`/api/local-ai/jobs/${id}/${what}`, body, { keepalive });

// A page that is closed or reloaded drops its jobs, so that their emails don't wait out the five minutes.
if (typeof window !== "undefined") {
  window.addEventListener("pagehide", () => {
    controllers.forEach((_controller, id) => void tell(id, "cancel", { reason: "cancelled" }, true).catch(() => undefined));
  });
}

/** The model couldn't do what it was given. Anything else (nothing answers, no access) would fail for any email. */
export const isAboutTheEmails = (problem: LocalProblem | "cancelled" | null) => problem === "too_long" || problem === "slow" || problem === "bad_answer";

/** The model is asked one thing at a time. */
let queue: Promise<unknown> = Promise.resolve();

function isJson(text: string): boolean {
  try {
    JSON.parse(text);
    return true;
  } catch {
    return false;
  }
}

/**
 * Ask the model what a job holds and hand its answer to the server. A broken answer is asked for once more. On any
 * failure the job is dropped, so that a later answer is refused, and what the server says then is returned with why.
 * ``saysUnusable``: the server is told when it is these emails the model couldn't do (Classify asks them one by one).
 */
export async function runJob(job: LocalJob, signal?: AbortSignal, saysUnusable = false): Promise<{ result: LocalResult | null; problem: LocalProblem | "cancelled" | null; words: string | null }> {
  const controller = new AbortController();
  const stop = () => controller.abort();
  // Stop (or leaving the page) can come while the job was still being made: no event would follow for it.
  if (signal?.aborted) stop();
  else signal?.addEventListener("abort", stop);
  controllers.set(job.id, controller);
  /** What the server said when the job had ended there: asking the model on would be for nothing. */
  let ended: string | null = null;
  /** The job is being answered or dropped: what a beat still under way says about it no longer matters. */
  let over = false;
  // Only "there is no such job" ends it. A missed beat (network, a busy server) is tried again at the next one.
  const beat = () =>
    tell(job.id, "alive").then(
      () => undefined,
      (error: unknown) => {
        if (over || !(error instanceof ApiError && error.status === 404)) return;
        ended = error.message;
        controller.abort();
      },
    );
  // Classify's job waits only two minutes to hear that a page has it. It is answered or dropped after this has been
  // heard, never beside it: the server could take the two the other way round, and know no such job any more.
  const heard = saysUnusable && !controller.signal.aborted ? beat() : Promise.resolve();
  const alive = window.setInterval(beat, ALIVE_MS);
  const before = queue;
  let release = () => undefined as void;
  queue = new Promise<void>((resolve) => (release = resolve));
  const config = getLocalConfig();
  try {
    await before;
    if (controller.signal.aborted || !config) throw new LocalAiError("setup");
    const key = getLocalKey();
    let retries = 1;
    const ask = async (again: boolean): Promise<string> => {
      const text = await askModel(config, key, job.request, again, controller.signal);
      if (isJson(text) || retries === 0) return text;
      retries -= 1;
      return askModel(config, key, job.request, true, controller.signal);
    };
    let text = await ask(false);
    await heard;
    for (;;) {
      try {
        const result = await tell(job.id, "answer", { text });
        over = true;
        return { result, problem: null, words: null };
      } catch (error) {
        if (!(error instanceof ApiError && error.code === "result_invalid")) throw error;
        if (retries === 0) throw new LocalAiError("bad_answer");
        retries -= 1;
        text = await ask(true);
      }
    }
  } catch (error) {
    await heard;
    over = true;
    const problem = ended ? null : controller.signal.aborted ? "cancelled" : error instanceof LocalAiError ? error.problem : null;
    const reason = problem === "cancelled" ? "cancelled" : saysUnusable && isAboutTheEmails(problem) ? "unusable" : "failed";
    const result = await tell(job.id, "cancel", { reason }).catch(() => null);
    const words = ended ?? (problem === "cancelled" ? null : problem ? problemWords(problem, config) : error instanceof Error ? error.message : "Something went wrong.");
    return { result, problem, words };
  } finally {
    window.clearInterval(alive);
    signal?.removeEventListener("abort", stop);
    controllers.delete(job.id);
    release();
  }
}

/**
 * One call of a library skill: the server's first answer holds the job. Returns what the click got, with the run as
 * it ended and the model's answer, so that the rest of a longer selection goes on (or stops) like with any AI.
 */
export async function runSkillJob(client: QueryClient, first: RunsStarted, job: LocalJob): Promise<RunsStarted> {
  const asked = answerGeneration();
  // The run shows on its rows while the model works.
  applyInboxPatch(client, first.inbox_patch, nextSeq());
  addActiveRuns(client, first.runs);
  show(job.id, { emails: job.emails.length });
  const { result, words } = await runJob(job);
  if (asked !== answerGeneration()) return { ...first, local_job: null }; // the caller drops it: somebody else is here
  if (words) show(job.id, { problem: words });
  else show(job.id, null);
  void client.invalidateQueries({ queryKey: queryKeys.runsAll });
  // It is over, and the click says so: taken off the rows here, so that the run poll doesn't say it a second time.
  const active = client.getQueryData<Inbox>(queryKeys.inbox)?.active_runs ?? [];
  setActiveRuns(client, active.filter((run) => !first.runs.some((mine) => mine.id === run.id)));
  const done = result?.started;
  if (!done) {
    // The job had ended already (expired, or asked again elsewhere): nothing more of this click is sent.
    return { ...first, local_job: null, runs: first.runs.map((run) => ({ ...run, status: "failed" as const })) };
  }
  const subjects = new Map(job.emails.map((email) => [email.thread_id, email.subject]));
  const runs = done.runs.map((run) => ({ ...run, thread_subjects: run.thread_ids.map((id) => subjects.get(id) ?? "") }));
  return { ...done, runs, remaining: first.remaining, ai: first.ai };
}

/**
 * One request of Classify: the server's answer holds a job for up to five emails. Returns what that request came to
 * once the model had answered, shaped like a chosen AI's answer, so that the repeats go on (or stop) the same way.
 */
export async function runClassifyJob(client: QueryClient, first: RunsStarted, job: LocalJob, signal?: AbortSignal): Promise<RunsStarted> {
  const asked = answerGeneration();
  applyInboxPatch(client, first.inbox_patch, nextSeq());
  addActiveRuns(client, first.runs);
  show(job.id, { emails: job.emails.length });
  const { result, problem, words } = await runJob(job, signal, true);
  if (asked !== answerGeneration()) return { ...first, local_job: null }; // the caller drops it: somebody else is here
  // What one email is too much for is said at the end with the rest; what stops everything is shown now.
  if (words && !isAboutTheEmails(problem)) show(job.id, { problem: words });
  else show(job.id, null);
  void client.invalidateQueries({ queryKey: queryKeys.runsAll });
  const active = client.getQueryData<Inbox>(queryKeys.inbox)?.active_runs ?? [];
  setActiveRuns(client, active.filter((run) => !first.runs.some((mine) => mine.id === run.id)));
  const done = result?.started;
  const ended = done?.runs ?? first.runs.map((run) => ({ ...run, status: "failed" as const }));
  const runs = [...new Map([...first.runs, ...ended].map((run) => [run.id, run])).values()].map((run) =>
    words && run.status === "failed" ? { ...run, error: { code: run.error?.code ?? "unexpected", message: words } } : run,
  );
  return {
    ...first,
    local_job: null,
    apart: job.apart,
    runs,
    inbox_patch: done?.inbox_patch ?? first.inbox_patch,
    archived: [...first.archived, ...(done?.archived ?? [])],
    remaining: first.remaining + (done?.retry_thread_ids?.length ?? 0),
    unsorted_thread_ids: done?.unsorted_thread_ids ?? [],
    retry_thread_ids: done?.retry_thread_ids ?? [],
  };
}

/** One step of Fresh Start on this computer: the server reads, the model here judges. */
export async function localStep(runId: string, signal: AbortSignal): Promise<{ run: FreshStartRun; problem: string | null }> {
  const step = await api.post<components["schemas"]["LocalStep"]>(`/api/local-ai/fresh-start/runs/${runId}/next`);
  if (!step.job) return { run: step.run, problem: null };
  const { result, words } = await runJob(step.job, signal);
  return { run: result?.fresh_start ?? step.run, problem: words };
}
