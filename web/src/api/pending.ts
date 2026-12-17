import { useSyncExternalStore } from "react";

/**
 * Threads with a write in flight. A row whose thread is here shows a spinner and disables its
 * controls until the server answers (guide 5.6). Counts, so two overlapping writes stay pending
 * until both are done.
 */
const counts = new Map<string, number>();
let snapshot: ReadonlySet<string> = new Set();
const listeners = new Set<() => void>();

function publish(): void {
  snapshot = new Set(counts.keys());
  listeners.forEach((listener) => listener());
}

export function beginPending(threadIds: readonly string[]): void {
  for (const id of threadIds) counts.set(id, (counts.get(id) ?? 0) + 1);
  publish();
}

export function endPending(threadIds: readonly string[]): void {
  for (const id of threadIds) {
    const left = (counts.get(id) ?? 0) - 1;
    if (left > 0) counts.set(id, left);
    else counts.delete(id);
  }
  publish();
}

function subscribe(listener: () => void): () => void {
  listeners.add(listener);
  return () => listeners.delete(listener);
}

/** The set of thread IDs with a write in flight. */
export function usePendingThreads(): ReadonlySet<string> {
  return useSyncExternalStore(subscribe, () => snapshot);
}
