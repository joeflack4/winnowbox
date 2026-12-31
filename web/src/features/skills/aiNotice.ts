import type { QueryClient } from "@tanstack/react-query";
import { useSyncExternalStore } from "react";
import { api } from "@/api/client";
import { queryKeys } from "@/api/keys";
import type { Action } from "@/api/models";
import type { components } from "@/api/types";

/**
 * Before the first library skill that a real AI answers, this browser is asked once: the emails leave for another
 * company. `ai_service` in the skill library says whether that is so.
 */
export const SKILL_LIBRARY_KEY = ["skill-library"] as const;
export const skillLibraryQuery = {
  queryKey: SKILL_LIBRARY_KEY,
  queryFn: () => api.get<components["schemas"]["SkillLibrary"]>("/api/skill-library"),
};
export const aiNotice = (service: string, passesOn: boolean) =>
  `the emails it reads go to ${service}${passesOn ? " and to the company that runs the AI model there" : ""}`;

const SEEN = "winnowbox:skills-ai-notice";
/** A skill click that ends without a word to the person: they said no, or they aren't the one here any more. */
export class NotConfirmed extends Error {
  constructor(message = "Not run. Nothing was sent.") {
    super(message);
  }
}

interface Question {
  service: string;
  passesOn: boolean;
  answer: (run: boolean) => void;
}

let question: Question | null = null;
const listeners = new Set<() => void>();
const set = (next: Question | null) => {
  question = next;
  listeners.forEach((listener) => listener());
};
const subscribe = (listener: () => void) => {
  listeners.add(listener);
  return () => void listeners.delete(listener);
};
export const useAiQuestion = () => useSyncExternalStore(subscribe, () => question);

/** Somebody else is here now: a question that is open was for the person before. */
export const dropAiQuestion = () => question?.answer(false);

/** Asked once for each company: another one is another question. */
function seen(service: string): boolean {
  try {
    return window.localStorage.getItem(SEEN) === service;
  } catch {
    return false; // storage blocked: ask each time
  }
}

/** Returns who the person was told would answer (`SkillLibrary.ai`), to send with the run: there, or nowhere. */
export async function confirmAiSkill(client: QueryClient, actionId: string): Promise<string | null> {
  const action = client.getQueryData<Action[]>(queryKeys.actions)?.find((a) => a.id === actionId);
  if (action && !action.skill?.startsWith("winnowbox:")) return null;
  // If this can't be loaded, the run stops with that error: nothing is sent without the question.
  const { ai_service: service, ai_passes_on: passesOn, ai = null } = await client.fetchQuery({ ...skillLibraryQuery, staleTime: 60_000 });
  if (!service || seen(service)) return ai;
  dropAiQuestion();
  const run = await new Promise<boolean>((resolve) => {
    set({
      service,
      passesOn,
      answer: (yes) => {
        set(null);
        resolve(yes);
      },
    });
  });
  if (!run) throw new NotConfirmed();
  try {
    window.localStorage.setItem(SEEN, service);
  } catch {
    // storage blocked: asked again next time
  }
  return ai;
}
