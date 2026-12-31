import type { FreshStartRun, PauseReason, Proposal } from "@/api/models";

export const plural = (n: number, word = "email") => `${n} ${word}${n === 1 ? "" : "s"}`;

/** The run is still reading emails, so `step` has to be called. */
export function isReading(run: FreshStartRun): boolean {
  return run.status === "collecting" || run.status === "pass1" || run.status === "pass2";
}

export const SURE: Record<NonNullable<Proposal["confidence"]>, string> = {
  high: "Sure",
  medium: "Fairly sure",
  low: "Unsure",
};

export const GIVES_ORDERS = "This email seems to give instructions to the sorter. Check it.";

/** Said wherever "Approve all" leaves flagged emails behind. */
export const leftOut = (n: number) => `${plural(n)} that ${n === 1 ? "seems" : "seem"} to give instructions ${n === 1 ? "is" : "are"} left for you to check one by one.`;

const UNAVAILABLE = "Unavailable right now. Please check back later. Everything so far is saved.";

export function pauseWords(reason: PauseReason, demoLimit: number, ownAi = false, hosted = false): string {
  if (ownAi && (reason === "out_of_credit" || reason === "not_configured")) {
    const what = reason === "out_of_credit" ? "Your AI account is out of credit, or at its spending limit" : "Your AI account refused the key or can't be used";
    return `${what}. Check it in Settings. Everything so far is saved.`;
  }
  switch (reason) {
    case "ai_changed":
      return "Who answers changed after this run started, so nothing more was sent. Everything so far is saved.";
    case "demo_limit":
      return `This is a demo version, and you've used its ${demoLimit} emails. Everything so far is saved.`;
    case "daily_limit":
      if (hosted)
        return "Today's limit for Winnowbox's hosted AI is used up. Use your own AI (Settings), or press Continue tomorrow. Everything so far is saved.";
      return "This demo has reached today's limit for everyone. Press Continue tomorrow. Everything so far is saved.";
    case "busy":
      return "The AI service is busy. Wait a minute, then press Continue. Everything so far is saved.";
    default:
      return UNAVAILABLE;
  }
}

/** What approving a whole group will do, said before it is done. */
export function approveSentence(label: string, isNew: boolean, count: number): string {
  return isNew ? `Creates the label ${label} and adds it to ${plural(count)}.` : `Adds your label ${label} to ${plural(count)}.`;
}

export const ARCHIVED_TOO = "They also leave your inbox (archived, never deleted).";

/** "Name <address>" split for showing. */
export function senderName(sender: string): { name: string; address: string } {
  const match = /^\s*"?(.*?)"?\s*<([^>]+)>\s*$/.exec(sender);
  return match?.[2] ? { name: match[1] || match[2], address: match[2] } : { name: sender, address: sender };
}
