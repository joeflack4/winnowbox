import { useSyncExternalStore } from "react";
import type { RunsStarted } from "@/api/models";
import type { components } from "@/api/types";
import { dropAiQuestion } from "./aiNotice";

/**
 * Answers a model gave in this page. Winnowbox doesn't store what an AI writes about your mail, so they live
 * only here, in memory: never in browser storage, and gone on reload or sign-out.
 */
export interface Held {
  answer: components["schemas"]["SkillAnswer"];
  subjects: Map<string, string>;
}

const held = new Map<string, Held>();
/** The answer that just arrived and hasn't been looked at yet. */
let fresh: string | null = null;
const listeners = new Set<() => void>();
const changed = () => listeners.forEach((listener) => listener());
const subscribe = (listener: () => void) => {
  listeners.add(listener);
  return () => void listeners.delete(listener);
};

export function holdAnswers(data: RunsStarted): void {
  for (const run of data.runs) {
    const answer = data.answers?.[run.id];
    if (!answer) continue;
    const subjects = run.thread_ids.flatMap((id, index) => {
      const subject = run.thread_subjects?.[index];
      return subject ? [[id, subject] as const] : [];
    });
    held.set(run.id, { answer, subjects: new Map(subjects) });
    fresh = run.id;
  }
  changed();
}

/**
 * Goes up each time answers are forgotten: somebody else signed in, or the session ended. A request notes it before
 * it is sent, and an answer that comes back under a later number was asked for by a session that is over.
 */
let generation = 0;
export const answerGeneration = () => generation;

export function forgetAnswers(): void {
  generation += 1;
  held.clear();
  fresh = null;
  changed();
  dropAiQuestion();
}

export function seenAnswer(): void {
  fresh = null;
  changed();
}

export const useHeldAnswer = (runId: string) => useSyncExternalStore(subscribe, () => held.get(runId));
export const useFreshAnswer = () => useSyncExternalStore(subscribe, () => fresh);
