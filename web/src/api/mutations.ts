import { confirmAiSkill, NotConfirmed, SKILL_LIBRARY_KEY } from "@/features/skills/aiNotice";
import { answerGeneration, holdAnswers } from "@/features/skills/held";
import { useCallback, useRef, useState } from "react";
import { useMutation, useQueryClient, type QueryClient, type QueryKey } from "@tanstack/react-query";
import { useToast, type ToastOptions } from "@/components/ui/toast";
import { checkForNewer } from "@/cache/freshness";
import { ApiError, api, newIdempotencyKey } from "./client";
import { addActiveRuns, applyInboxPatch, nextSeq } from "./inbox-cache";
import { queryKeys } from "./keys";
import type {
  Action,
  ActionInput,
  ActionPatch,
  Inbox,
  InboxPatch,
  JobArgs,
  Label,
  Run,
  RunsStarted,
  SendResult,
  Status,
  ThreadChanges,
  ThreadResult,
} from "./models";
import { beginPending, endPending } from "./pending";
import { cannotAsk } from "@/features/local-ai/client";
import { LOCAL_AI, saveClassifyPace } from "@/features/local-ai/config";
import { runClassifyJob, runSkillJob, sayCannot } from "@/features/local-ai/jobs";

/** What a `send` function gets: the key to put on the request. One per click. */
export interface SendContext {
  key: string;
}

/** The message to show for any thrown error. */
export function errorMessage(error: unknown): string {
  if (error instanceof ApiError) return error.message;
  return error instanceof Error ? error.message : "Something went wrong.";
}

interface ApiMutationConfig<TVars, TData> {
  /** Make the request. Pass `ctx.key` as `idempotencyKey`. Called once per click. */
  send: (vars: TVars, ctx: SendContext) => Promise<TData>;
  /** Toast title when it throws. The server's message is the description. */
  errorTitle: string | ((vars: TVars) => string);
  /** Queries to refetch after success. */
  invalidate?: readonly QueryKey[];
  onSuccess?: (data: TData, vars: TVars) => void;
}

/**
 * The base for every write. Each call of `mutate` is one click: it gets a new Idempotency-Key,
 * which the client reuses if that request is retried after a network error. A thrown error shows
 * a toast. WP7 and WP8: build on this (or on `useThreadMutation`) rather than calling `fetch`.
 */
export function useApiMutation<TVars, TData>(config: ApiMutationConfig<TVars, TData>) {
  const client = useQueryClient();
  const { toast } = useToast();
  return useMutation<TData, unknown, TVars>({
    mutationFn: (vars) => config.send(vars, { key: newIdempotencyKey() }),
    onSuccess: (data, vars) => {
      config.invalidate?.forEach((queryKey) => void client.invalidateQueries({ queryKey }));
      config.onSuccess?.(data, vars);
    },
    onError: (error, vars) => {
      if (error instanceof NotConfirmed || (error instanceof ApiError && error.code === "unauthorized")) return;
      const title = typeof config.errorTitle === "function" ? config.errorTitle(vars) : config.errorTitle;
      toast({ title, description: errorMessage(error), tone: "danger" });
    },
  });
}

interface ThreadMutationConfig<TVars, TData> extends Omit<ApiMutationConfig<TVars, TData>, "send"> {
  /** Threads whose rows show a spinner and are disabled until the answer arrives. */
  threadIds: (vars: TVars) => readonly string[];
  send: (vars: TVars, ctx: SendContext) => Promise<TData>;
  /** Apply the answer to the cache. The default applies `data.inbox_patch` when there is one. */
  apply?: (client: QueryClient, data: TData, seq: number) => void;
}

/**
 * A write on threads: the rows are pending while it runs, and the cache changes only from the
 * server's answer, guarded so an older answer cannot overwrite a newer one.
 */
export function useThreadMutation<TVars, TData>(config: ThreadMutationConfig<TVars, TData>) {
  const client = useQueryClient();
  return useApiMutation<TVars, TData>({
    ...config,
    send: async (vars, ctx) => {
      const ids = config.threadIds(vars);
      beginPending(ids);
      try {
        await checkForNewer(client, ids);
        const seq = nextSeq();
        const data = await config.send(vars, ctx);
        if (config.apply) config.apply(client, data, seq);
        else {
          const patch = (data as { inbox_patch?: InboxPatch }).inbox_patch;
          if (patch) applyInboxPatch(client, patch, seq);
        }
        return data;
      } finally {
        endPending(ids);
      }
    },
  });
}

// ---- results ---------------------------------------------------------------------------------

export interface ResultSummary {
  ok: number;
  failed: number;
  /** Threads that were already confirmed or no longer apply. */
  skipped: number;
  failedIds: string[];
  firstError: string | null;
}

/** Count the per-thread results of a change, so callers can say what worked and what failed. */
export function summarizeResults(results: readonly ThreadResult[]): ResultSummary {
  const summary: ResultSummary = { ok: 0, failed: 0, skipped: 0, failedIds: [], firstError: null };
  for (const result of results) {
    if (result.status === "ok") summary.ok += 1;
    else if (result.status === "failed") {
      summary.failed += 1;
      summary.failedIds.push(result.thread_id);
      summary.firstError ??= result.error ?? null;
    } else summary.skipped += 1;
  }
  return summary;
}

const plural = (n: number, word: string) => `${n} ${word}${n === 1 ? "" : "s"}`;

/** The toast for a finished change: "Archived 3 threads", or what failed. `verb` is past tense. */
export function resultToast(results: readonly ThreadResult[], verb: string, singleTitle?: string): ToastOptions {
  const { ok, failed, skipped, firstError } = summarizeResults(results);
  if (failed === 0 && skipped === 0 && ok === 1) return { title: singleTitle ?? verb, tone: "ok" };
  if (failed === 0) {
    const extra = skipped ? `, ${skipped} already up to date` : "";
    return { title: `${verb} ${plural(ok, "thread")}${extra}`, tone: skipped && !ok ? "info" : "ok" };
  }
  return {
    title: ok ? `${verb} ${ok} of ${ok + failed}; ${failed} failed` : `Could not change ${plural(failed, "thread")}`,
    description: firstError ?? undefined,
    tone: "danger",
  };
}

// ---- thread writes ---------------------------------------------------------------------------

/** Archive threads (removes INBOX). */
export function useArchive() {
  return useThreadMutation<{ thread_ids: string[] }, ThreadChanges>({
    threadIds: (vars) => vars.thread_ids,
    send: (vars, ctx) => api.post("/api/threads/archive", vars, { idempotencyKey: ctx.key }),
    errorTitle: "Couldn't archive",
  });
}

/** Move threads to Gmail's trash. Ask the owner first. */
export function useTrash() {
  return useThreadMutation<{ thread_ids: string[] }, ThreadChanges>({
    threadIds: (vars) => vars.thread_ids,
    send: (vars, ctx) => api.post("/api/threads/trash", vars, { idempotencyKey: ctx.key }),
    errorTitle: "Couldn't delete",
  });
}

/** Confirm classification: each item names the AI label of the section it was checked in. */
export function useConfirmClassification() {
  return useThreadMutation<{ items: { thread_id: string; ai_label_id: string }[] }, ThreadChanges>({
    threadIds: (vars) => vars.items.map((item) => item.thread_id),
    send: (vars, ctx) => api.post("/api/threads/confirm", vars, { idempotencyKey: ctx.key }),
    errorTitle: "Couldn't confirm",
  });
}

/** Add and remove Gmail labels (label IDs) on threads. */
export function useChangeLabels() {
  return useThreadMutation<{ thread_ids: string[]; add: string[]; remove: string[] }, ThreadChanges>({
    threadIds: (vars) => vars.thread_ids,
    send: (vars, ctx) => api.post("/api/threads/labels", vars, { idempotencyKey: ctx.key }),
    errorTitle: "Couldn't change labels",
  });
}

/** Replace the threads' groupable labels with one (move to group). */
export function useMoveThreads() {
  return useThreadMutation<{ thread_ids: string[]; label_id: string | null }, ThreadChanges>({
    threadIds: (vars) => vars.thread_ids,
    send: (vars, ctx) => api.post("/api/threads/move", vars, { idempotencyKey: ctx.key }),
    errorTitle: "Couldn't move",
  });
}

function applyRunsStarted(client: QueryClient, data: RunsStarted, seq: number) {
  holdAnswers(data);
  applyInboxPatch(client, data.inbox_patch, seq);
  addActiveRuns(client, data.runs);
  // A model answers inside the request, so its run is over already and no polling will bring it.
  if (data.answers || (data.ai && data.ai !== "default")) void client.invalidateQueries({ queryKey: queryKeys.runsAll });
}

/** Emails in one call to a chosen AI (`GROUP` in app/api/classify_ai.py). */
export const AI_GROUP = 5;

/** Most repeats of one click (a safety net: a request takes at most 300 emails, and each repeat handles some). */
const MAX_REPEATS = 300;

/** Classify on a chosen AI: who the page said would read, so that a click goes there or nowhere. */
function classifyAi(client: QueryClient): string | null {
  const classify = client.getQueryData<Status>(queryKeys.status)?.classify;
  return classify?.ai ?? null; // also "default": a page that says Claude sends to no other
}

const onTheirAi = (data: RunsStarted) => Boolean(data.ai) && data.ai !== "default";

/** A call the AI would not take, or whose answer couldn't be read: about those emails, not about the account. */
export const isBadAnswer = (run: Run) => run.status === "failed" && (run.error?.code === "ai_refused" || run.error?.code === "result_invalid");

/** A run that failed (the AI is out of credit, say) stops the repeats: the next would fail the same way. */
const failed = (data: RunsStarted) => data.runs.some((run) => run.status === "failed" && !(onTheirAi(data) && isBadAnswer(run)));

/** This many unreadable answers in a row, and it is the model rather than the emails. */
const MAX_BAD_ANSWERS = 3;

/** How many of the latest answers in a row were bad, counting on from ``before``. */
function badInARow(data: RunsStarted, before: number): number {
  if (!onTheirAi(data)) return 0;
  // On this computer, email that gives orders has a request to itself, first: what the model can't do with it says
  // nothing about the rest. The server allows five such requests in ten minutes, which is its own limit.
  if (data.apart) return before;
  return data.runs.reduce((count, run) => (isBadAnswer(run) ? count + 1 : run.status === "completed" ? 0 : count), before);
}

function handledIds(data: RunsStarted): string[] {
  const again = new Set(data.retry_thread_ids ?? []);
  return [
    ...data.runs.flatMap((run) => run.thread_ids),
    ...data.archived.map((item) => item.thread_id),
    ...(data.held_thread_ids ?? []),
  ].filter((id) => !again.has(id));
}

const leftOutIn = (data: RunsStarted) => Object.values(data.answers ?? {}).flatMap((answer) => answer.left_out_thread_ids ?? []);

/** Which of ``ids`` a click did nothing for: not in a run that worked, nor archived. */
export function notReached(ids: readonly string[], data: RunsStarted): string[] {
  const done = new Set([
    ...data.runs.filter((run) => run.status !== "failed").flatMap((run) => run.thread_ids),
    ...data.archived.filter((item) => item.status !== "failed").map((item) => item.thread_id),
  ]);
  for (const id of data.left_out ?? []) done.delete(id);
  return ids.filter((id) => !done.has(id));
}

/**
 * Classify reads a bounded part of the mail per request and answers with `remaining`. Repeat it (a new
 * key each time) until nothing remains. Stop on any error (it throws, and the earlier parts stay applied)
 * or when a request makes no progress. `request` gets the threads handled so far (row and bulk classify
 * send only the rest) and the key to use; it returns null when there is nothing left to send.
 */
async function repeatWhileRemaining(
  client: QueryClient,
  first: RunsStarted,
  request: (handled: ReadonlySet<string>, key: string, sofar: RunsStarted) => Promise<RunsStarted> | null,
  {
    onProgress,
    keepPartial = false,
    stopped,
    maxCalls,
  }: {
    onProgress?: (remaining: number) => void;
    /** Asked before each repeat: has the person pressed Stop? */
    stopped?: () => boolean;
    /** The most requests to a model: about twice what the person was told. */
    maxCalls?: number;
    /** An error stops the repeats and is handed back with what was done, instead of thrown. */
    keepPartial?: boolean;
  } = {},
): Promise<RunsStarted> {
  const handled = new Set(handledIds(first));
  let merged: RunsStarted = { ...first, left_out: leftOutIn(first) };
  let bad = badInARow(first, 0);
  for (let i = 0; i < MAX_REPEATS && merged.remaining > 0 && !failed(merged); i += 1) {
    if (bad >= MAX_BAD_ANSWERS) return { ...merged, stopped: `The AI gave ${bad} answers in a row that couldn't be used.` };
    if (stopped?.()) return { ...merged, stopped: "You stopped it." };
    if (maxCalls !== undefined && merged.runs.length >= maxCalls) {
      return { ...merged, stopped: `It made ${merged.runs.length} requests, about twice what was said, so it stopped.` };
    }
    onProgress?.(merged.remaining);
    const seq = nextSeq();
    let next: RunsStarted;
    try {
      const pending = request(handled, newIdempotencyKey(), merged);
      if (pending === null) break;
      next = await pending;
    } catch (error) {
      const gone = error instanceof NotConfirmed || (error instanceof ApiError && error.code === "unauthorized");
      if (!keepPartial || gone) throw error;
      return { ...merged, stopped: errorMessage(error) };
    }
    applyRunsStarted(client, next, seq);
    const before = handled.size;
    handledIds(next).forEach((id) => handled.add(id));
    const progressed = handled.size > before || next.remaining < merged.remaining || Boolean(next.retry_thread_ids?.length);
    bad = badInARow(next, bad);
    merged = {
      ...next,
      runs: [...new Map([...merged.runs, ...next.runs].map((run) => [run.id, run])).values()],
      archived: [...merged.archived, ...next.archived],
      held_thread_ids: [...(merged.held_thread_ids ?? []), ...(next.held_thread_ids ?? [])],
      left_out: [...(merged.left_out ?? []), ...leftOutIn(next)],
      unsorted_thread_ids: [...(merged.unsorted_thread_ids ?? []), ...(next.unsorted_thread_ids ?? [])],
    };
    if (!progressed) break;
  }
  return merged;
}

/** Start a skill action on threads of one section. Optional `args` only for apply-to-jobs. */
export function useRunAction() {
  const client = useQueryClient();
  return useThreadMutation<
    { action_id: string; thread_ids: string[]; section_key: string; args?: JobArgs; sections?: Record<string, string> },
    RunsStarted
  >({
    threadIds: (vars) => vars.thread_ids,
    send: async (vars, ctx) => {
      const asked = answerGeneration();
      // Who the person was told answers. Every request says so: there, or nowhere.
      let ai = await confirmAiSkill(client, vars.action_id);
      const actions = client.getQueryData<Action[]>(queryKeys.actions);
      if (actions?.find((a) => a.id === vars.action_id)?.handler === "classify") ai = classifyAi(client);
      const local = ai === LOCAL_AI && actions?.find((a) => a.id === vars.action_id)?.handler === "classify";
      const cannot = local ? cannotAsk() : null;
      if (cannot) {
        sayCannot(cannot); // said, with the way to the setup, before anything is asked for
        throw new NotConfirmed(cannot);
      }
      const post = async (threadIds: string[], key: string) => {
        let data = await api
          .post<RunsStarted>(
            `/api/actions/${encodeURIComponent(vars.action_id)}/run`,
            // One email left is checked against its own section; several, against whichever they are in.
            { thread_ids: threadIds, section_key: vars.sections?.[threadIds[0]!] ?? vars.section_key, args: vars.args ?? null, ...(ai ? { ai } : {}), ...(local ? { asks_local: true } : {}) },
            { idempotencyKey: key },
          )
          .catch((error: unknown) => {
            // Perhaps who answers changed: ask again before the next click.
            void client.invalidateQueries({ queryKey: SKILL_LIBRARY_KEY });
            void client.invalidateQueries({ queryKey: queryKeys.status });
            throw error;
          });
        // The AI is a model on this computer: the run waits for this page to ask it.
        if (data.local_job && asked === answerGeneration()) {
          data = local ? await runClassifyJob(client, data, data.local_job) : await runSkillJob(client, data, data.local_job);
        }
        // Somebody else signed in, or the session ended, while this was being answered. All of it is dropped: the
        // answer, and the labels and sections of the inbox it was asked from.
        if (asked !== answerGeneration()) throw new NotConfirmed("Dropped: somebody else is here now.");
        return data;
      };
      const first = await post(vars.thread_ids, ctx.key);
      ai = first.ai ?? ai;
      if (first.remaining === 0) return { ...first, left_out: leftOutIn(first) };
      applyRunsStarted(client, first, nextSeq());
      return repeatWhileRemaining(
        client,
        first,
        (handled, key) => {
          const rest = vars.thread_ids.filter((id) => !handled.has(id));
          return rest.length > 0 ? post(rest, key) : null;
        },
        { keepPartial: true },
      );
    },
    apply: applyRunsStarted,
    errorTitle: "Couldn't start the action",
  });
}

/** Classify every Uncategorized thread, in as many requests as it takes. `remaining` is the progress. */
export function useClassifyAll() {
  const client = useQueryClient();
  const [remaining, setRemaining] = useState<number | null>(null);
  const [stopping, setStopping] = useState(false);
  /** Roughly how long the rest will take on this computer, from the requests so far. */
  const [left, setLeft] = useState<number | null>(null);
  const stop = useRef(false);
  const asking = useRef<AbortController | null>(null);
  const mutation = useApiMutation<number | void, RunsStarted>({
    send: async (maxCalls, ctx) => {
      let ai = classifyAi(client);
      stop.current = false;
      setStopping(false);
      asking.current = new AbortController();
      const asked = answerGeneration();
      // How long the requests took whose answer was used: a stopped or failed one says nothing about the pace.
      let took = 0;
      let jobs = 0;
      const post = (key: string, skip: string[] = []) => {
        const began = Date.now();
        return api
          .post<RunsStarted>(
            "/api/classify-all",
            { ...(skip.length > 0 ? { skip_thread_ids: skip } : {}), ...(ai ? { ai } : {}), ...(ai === LOCAL_AI ? { asks_local: true } : {}) },
            { idempotencyKey: key },
          )
          .catch((error: unknown) => {
            void client.invalidateQueries({ queryKey: queryKeys.status }); // perhaps who classifies changed
            throw error;
          })
          .then(async (data) => {
            // The AI is a model on this computer: this page asks it, and the next request waits for that.
            if (!data.local_job || asked !== answerGeneration()) return data;
            const done = await runClassifyJob(client, data, data.local_job, asking.current?.signal);
            if (asked !== answerGeneration()) throw new NotConfirmed("Dropped: somebody else is here now.");
            const waiting = new Set(data.runs.filter((run) => run.status === "applying").map((run) => run.id));
            if (done.runs.some((run) => waiting.has(run.id) && run.status === "completed")) {
              took += Date.now() - began;
              jobs += 1;
              saveClassifyPace(took / jobs);
            }
            return done;
          });
      };
      try {
        const seq = nextSeq();
        const first = await post(ctx.key);
        ai = first.ai ?? ai;
        applyRunsStarted(client, first, seq);
        // What was dealt with or held back is not asked about again, or it would be read over and over.
        const data = await repeatWhileRemaining(client, first, (handled, key) => post(key, [...handled]), {
          onProgress: (waiting) => {
            setRemaining(waiting);
            setLeft(jobs > 0 ? (took / jobs) * Math.ceil(waiting / AI_GROUP) : null);
          },
          // On their own AI an error half-way says what was done. Claude's goes as it did.
          keepPartial: onTheirAi(first),
          stopped: () => stop.current,
          maxCalls: maxCalls ?? undefined,
        });
        // A request under way on this computer is stopped too, and may have been the last.
        return ai === LOCAL_AI && stop.current ? { ...data, stopped: "You stopped it." } : data;
      } finally {
        setRemaining(null);
        setLeft(null);
      }
    },
    errorTitle: "Couldn't start classification",
  });
  /** No further request is made; the one under way finishes and what it did is kept. */
  const stopNow = useCallback(() => {
    stop.current = true;
    setStopping(true);
    asking.current?.abort(); // a model on this computer can take minutes: don't wait for it
  }, []);
  return { ...mutation, remaining, left, stopping, stop: stopNow };
}

interface SendVars {
  to: string[];
  cc: string[];
  text: string;
}

function applySendResult(client: QueryClient, threadId: string, result: SendResult) {
  const inbox = client.getQueryData<Inbox>(queryKeys.inbox);
  if (result.thread && inbox?.threads[threadId]) {
    client.setQueryData<Inbox>(queryKeys.inbox, { ...inbox, threads: { ...inbox.threads, [threadId]: result.thread } });
  }
  void client.invalidateQueries({ queryKey: queryKeys.thread(threadId) });
}

/** Send a reply. The answer has no text: reload the thread (done here) to show the new message. */
export function useSendReply(threadId: string) {
  const client = useQueryClient();
  return useApiMutation<SendVars & { in_reply_to_message_id: string }, SendResult>({
    send: async (vars, ctx) => {
      await checkForNewer(client, [threadId]);
      return api.post(`/api/threads/${encodeURIComponent(threadId)}/reply`, vars, { idempotencyKey: ctx.key });
    },
    onSuccess: (data) => applySendResult(client, threadId, data),
    errorTitle: "Couldn't send the reply",
  });
}

/** Forward one message of the thread. */
export function useSendForward(threadId: string) {
  const client = useQueryClient();
  return useApiMutation<SendVars & { message_id: string }, SendResult>({
    send: (vars, ctx) => api.post(`/api/threads/${encodeURIComponent(threadId)}/forward`, vars, { idempotencyKey: ctx.key }),
    onSuccess: (data) => applySendResult(client, threadId, data),
    errorTitle: "Couldn't forward",
  });
}

// ---- labels, runs, actions -------------------------------------------------------------------

export function useCreateLabel() {
  return useApiMutation<{ name: string }, Label>({
    send: (vars, ctx) => api.post("/api/labels", vars, { idempotencyKey: ctx.key }),
    invalidate: [queryKeys.labels, queryKeys.inbox],
    errorTitle: "Couldn't create the label",
  });
}

export function useRenameLabel() {
  return useApiMutation<{ id: string; name: string }, Label>({
    send: (vars, ctx) => api.patch(`/api/labels/${encodeURIComponent(vars.id)}`, { name: vars.name }, { idempotencyKey: ctx.key }),
    invalidate: [queryKeys.labels, queryKeys.inbox, queryKeys.settings],
    errorTitle: "Couldn't rename the label",
  });
}

export function useDeleteLabel() {
  return useApiMutation<{ id: string }, void>({
    send: (vars, ctx) => api.delete(`/api/labels/${encodeURIComponent(vars.id)}`, { idempotencyKey: ctx.key }),
    invalidate: [queryKeys.labels, queryKeys.inbox, queryKeys.settings],
    errorTitle: "Couldn't delete the label",
  });
}

/** Stop waiting for a run. The Claude session itself keeps going. */
export function useCancelRun() {
  const client = useQueryClient();
  return useApiMutation<{ id: string }, Run>({
    send: (vars, ctx) => api.post(`/api/runs/${encodeURIComponent(vars.id)}/cancel`, undefined, { idempotencyKey: ctx.key }),
    onSuccess: (run) => {
      client.setQueryData(queryKeys.run(run.id), run);
      void client.invalidateQueries({ queryKey: queryKeys.inbox });
      void client.invalidateQueries({ queryKey: queryKeys.runsAll });
    },
    errorTitle: "Couldn't cancel the run",
  });
}

export function useCreateAction() {
  return useApiMutation<ActionInput, Action>({
    send: (vars, ctx) => api.post("/api/actions", vars, { idempotencyKey: ctx.key }),
    invalidate: [queryKeys.actions, queryKeys.inbox],
    errorTitle: "Couldn't create the action",
  });
}

export function useUpdateAction() {
  return useApiMutation<{ id: string; patch: ActionPatch }, Action>({
    send: (vars, ctx) => api.patch(`/api/actions/${encodeURIComponent(vars.id)}`, vars.patch, { idempotencyKey: ctx.key }),
    invalidate: [queryKeys.actions, queryKeys.inbox],
    errorTitle: "Couldn't save the action",
  });
}

export function useDeleteAction() {
  return useApiMutation<{ id: string }, void>({
    send: (vars, ctx) => api.delete(`/api/actions/${encodeURIComponent(vars.id)}`, { idempotencyKey: ctx.key }),
    invalidate: [queryKeys.actions, queryKeys.inbox],
    errorTitle: "Couldn't delete the action",
  });
}

export function useReorderActions() {
  return useApiMutation<{ ids: string[] }, Action[]>({
    send: (vars, ctx) => api.put("/api/actions/order", vars, { idempotencyKey: ctx.key }),
    invalidate: [queryKeys.actions, queryKeys.inbox],
    errorTitle: "Couldn't save the order",
  });
}
