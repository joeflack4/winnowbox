/**
 * Unsent reply and forward drafts, kept in memory only while this page is open, so closing a
 * thread (or collapsing its section) does not throw away what the owner typed. Nothing is written
 * to storage: message text never leaves the page except through Send (guide 3, "no bodies").
 */
export type ReplyMode = "reply" | "forward";

export interface ModeDraft {
  to: string[];
  cc: string[];
  text: string;
}

export interface Draft {
  mode: ReplyMode;
  /** The message a forward carries (the server adds its text). Null means the newest. */
  forwardMessageId: string | null;
  reply: ModeDraft;
  forward: ModeDraft;
}

const drafts = new Map<string, Draft>();
const live = new Map<string, number>();

export function getDraft(threadId: string): Draft | undefined {
  return drafts.get(threadId);
}

export function saveDraft(threadId: string, draft: Draft): void {
  drafts.set(threadId, draft);
}

export function clearDraft(threadId: string): void {
  drafts.delete(threadId);
}

/** True when the owner has typed a message that was not sent. */
export function hasUnsentText(threadId: string): boolean {
  const draft = drafts.get(threadId);
  return Boolean(draft && (draft.reply.text.trim() || draft.forward.text.trim()));
}

/** Count open panels for a thread, so a close can be told from a re-mount. Returns the count after. */
export function panelMounted(threadId: string): void {
  live.set(threadId, (live.get(threadId) ?? 0) + 1);
}

export function panelUnmounted(threadId: string): number {
  const left = (live.get(threadId) ?? 1) - 1;
  if (left > 0) live.set(threadId, left);
  else live.delete(threadId);
  return left;
}

export function openPanels(threadId: string): number {
  return live.get(threadId) ?? 0;
}

/** For tests: forget everything. */
export function resetDrafts(): void {
  drafts.clear();
  live.clear();
}
