import type { QueryClient } from "@tanstack/react-query";
import { queryKeys } from "./keys";
import type { Inbox, InboxPatch, Run, RunSummary } from "./models";

/**
 * Applying server answers to the cached inbox (guide 5.6). Rows change only from these answers.
 *
 * Answers can arrive out of order. Every request takes a number (`nextSeq`) when it STARTS. An
 * answer may replace the whole `labels` and `sections` lists only if no newer request has already
 * done so, and may touch a thread only if no newer request has already touched that thread. An
 * older answer that loses is dropped, so it can never undo a newer one.
 */
interface Guard {
  wholeSeq: number;
  threadSeq: Map<string, number>;
}

const guards = new WeakMap<QueryClient, Guard>();
let counter = 0;

/** A number for a request that is about to start. Later requests get bigger numbers. */
export function nextSeq(): number {
  counter += 1;
  return counter;
}

let reloadSeq = 0;

/**
 * The server had just started, refused the changes in flight and has now been given the inbox by a sync. Those
 * changes are sent again after it, so their answers are newer than the sync, though they began before it.
 */
export function changesSentAgain(): void {
  reloadSeq = nextSeq();
}

/** The number an answer counts with: after the reload if its change began before it, and still in their own order. */
function currentSeq(seq: number): number {
  return seq < reloadSeq ? reloadSeq + seq / (reloadSeq + 1) : seq;
}

function guardOf(client: QueryClient): Guard {
  let guard = guards.get(client);
  if (!guard) {
    guard = { wholeSeq: 0, threadSeq: new Map() };
    guards.set(client, guard);
  }
  return guard;
}

/** Statuses of a run that is still in flight. */
export const ACTIVE_RUN_STATUSES: ReadonlySet<string> = new Set(["queued", "firing", "running", "needs_input", "applying"]);

export function toRunSummary(run: Run | RunSummary): RunSummary {
  return {
    id: run.id,
    action_id: run.action_id,
    kind: run.kind,
    status: run.status,
    thread_ids: run.thread_ids,
    session_url: run.session_url,
  };
}

/**
 * Merge a freshly loaded inbox (GET /api/inbox, or a finished sync) into the cache. Returns the
 * value to store. If a newer answer was already applied, the older load is dropped.
 */
export function mergeFetchedInbox(client: QueryClient, incoming: Inbox, seq: number): Inbox {
  const guard = guardOf(client);
  const current = client.getQueryData<Inbox>(queryKeys.inbox);
  if (current && seq < guard.wholeSeq) return current;

  const threads: Inbox["threads"] = {};
  for (const [id, thread] of Object.entries(incoming.threads)) {
    const stamp = guard.threadSeq.get(id) ?? 0;
    if (stamp > seq) {
      // A newer answer decided this thread: keep that, or keep it gone.
      const kept = current?.threads[id];
      if (kept) threads[id] = kept;
      continue;
    }
    threads[id] = thread;
    guard.threadSeq.set(id, seq);
  }
  guard.wholeSeq = seq;
  return { ...incoming, threads };
}

/** Store a loaded inbox in the cache (used by sync). */
export function storeFetchedInbox(client: QueryClient, incoming: Inbox, seq: number): void {
  client.setQueryData<Inbox>(queryKeys.inbox, mergeFetchedInbox(client, incoming, seq));
}

/** Pure part of `applyInboxPatch`, exported for tests. */
export function patchInbox(guard: Guard, inbox: Inbox, patch: InboxPatch, seq: number): Inbox {
  const next: Inbox = { ...inbox, threads: { ...inbox.threads } };
  if (seq >= guard.wholeSeq) {
    next.labels = patch.labels;
    next.sections = patch.sections;
    guard.wholeSeq = seq;
  }
  for (const [id, thread] of Object.entries(patch.threads)) {
    if (seq < (guard.threadSeq.get(id) ?? 0)) continue;
    next.threads[id] = thread;
    guard.threadSeq.set(id, seq);
  }
  for (const id of patch.removed_thread_ids) {
    if (seq < (guard.threadSeq.get(id) ?? 0)) continue;
    delete next.threads[id];
    guard.threadSeq.set(id, seq);
  }
  return next;
}

/** Apply a server `inbox_patch` to the cached inbox, guarded against older answers. */
export function applyInboxPatch(client: QueryClient, patch: InboxPatch, seq: number): void {
  const inbox = client.getQueryData<Inbox>(queryKeys.inbox);
  if (!inbox) return;
  client.setQueryData<Inbox>(queryKeys.inbox, patchInbox(guardOf(client), inbox, patch, currentSeq(seq)));
}

/** Put runs the server just started into the cached list of active runs. */
export function addActiveRuns(client: QueryClient, runs: readonly Run[]): void {
  const inbox = client.getQueryData<Inbox>(queryKeys.inbox);
  if (!inbox) return;
  const unique = new Map(runs.filter((run) => ACTIVE_RUN_STATUSES.has(run.status)).map((run) => [run.id, toRunSummary(run)]));
  const incoming = [...unique.values()];
  if (incoming.length === 0) return;
  const ids = new Set(unique.keys());
  client.setQueryData<Inbox>(queryKeys.inbox, {
    ...inbox,
    active_runs: [...inbox.active_runs.filter((run) => !ids.has(run.id)), ...incoming],
  });
}

/** Replace the cached active runs with what a poll returned. */
export function setActiveRuns(client: QueryClient, runs: readonly (Run | RunSummary)[]): void {
  const inbox = client.getQueryData<Inbox>(queryKeys.inbox);
  if (!inbox) return;
  client.setQueryData<Inbox>(queryKeys.inbox, { ...inbox, active_runs: runs.map(toRunSummary) });
}
