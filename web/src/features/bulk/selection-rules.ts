import type { Action, Label, Section } from "@/api/models";
import type { BulkSelectionItem } from "@/features/inbox/slots";

/** Handlers the bar offers as its own button: the menu lists them, off, and says which button to use. */
const OWN_BUTTON: Record<string, string> = {
  confirm_classification: "Use Confirm classification in this bar (it shows when every checked email is in an AI section).",
  archive: "Use Archive in this bar.",
  trash: "Use Delete in this bar.",
};
/** Handlers that make no sense for many emails at once. */
const ONE_AT_A_TIME = new Set<string>(["apply_to_jobs", "reply", "forward"]);

/** Why an action can't run on several emails at once, or null when it can. */
export function bulkBlockReason(action: Action): string | null {
  if (action.handler && OWN_BUTTON[action.handler]) return OWN_BUTTON[action.handler]!;
  if (action.key === "apply-to-jobs" || (action.handler && ONE_AT_A_TIME.has(action.handler))) return "Works on one email at a time.";
  if (action.handler === "classify_all" || action.visibility.type === "top_bar") return "Runs from the top bar.";
  if (action.draft) return "Still a draft.";
  if (action.kind !== "skill") return "Works on one email at a time.";
  return null;
}

/** True when every checked thread was checked in an AI section, so Confirm applies to each (guide 9.4). */
export function allInAiSections(items: readonly BulkSelectionItem[], sections: ReadonlyMap<string, Section>): boolean {
  return (
    items.length > 0 &&
    items.every((item) => {
      const section = sections.get(item.sectionKey);
      return section?.kind === "ai" && Boolean(section.label_id);
    })
  );
}

/** One confirm entry per item, each with the AI label of the section it was checked in. */
export function confirmItems(
  items: readonly BulkSelectionItem[],
  sections: ReadonlyMap<string, Section>,
): { thread_id: string; ai_label_id: string }[] {
  return items.flatMap((item) => {
    const labelId = sections.get(item.sectionKey)?.label_id;
    return labelId ? [{ thread_id: item.threadId, ai_label_id: labelId }] : [];
  });
}

const MAX_APART_RUNS = 5;

/** What the page knows of an email, to count calls. */
type Known = { sender: string; orders_ai?: boolean } | undefined;

/**
 * AI calls of this action on these emails, and how many of them are for emails that seem to give orders to an AI (by
 * sender and subject, which is what the page knows): those go apart, one sender's together, at most 5. A library
 * skill's long emails can make it more than this.
 */
export function callsFor(action: Action, ids: readonly string[], threads: Readonly<Record<string, Known>>): { calls: number; apart: number } {
  const per = action.together ? action.per_call_limit : 1;
  const odd = per > 1 && !action.skill?.startsWith("winnowbox:") ? ids.filter((id) => threads[id]?.orders_ai) : [];
  const apart = Math.min(MAX_APART_RUNS, new Set(odd.map((id) => threads[id]!.sender)).size);
  return { calls: Math.ceil((ids.length - odd.length) / per) + apart, apart };
}

export interface BulkActionItem {
  action: Action;
  /** Set when the action can't run on several emails at once; it is listed, off, with this as its tooltip. */
  blockedReason: string | null;
}

/**
 * The actions the "Actions" menu lists: the same list a row's menu shows (the section's `action_ids`, in its
 * order), kept to those every checked row's section has. Ones that can't run on many emails at once are still
 * listed, off, with the reason, so the two menus always match.
 */
export function bulkActionItems(
  items: readonly BulkSelectionItem[],
  sections: ReadonlyMap<string, Section>,
  actions: readonly Action[],
): BulkActionItem[] {
  const keys = [...new Set(items.map((item) => item.sectionKey))];
  const lists = keys.map((key) => sections.get(key)?.action_ids ?? []);
  if (lists.length === 0) return [];
  const common = lists.reduce<string[]>((kept, next) => kept.filter((id) => next.includes(id)), [...(lists[0] ?? [])]);
  const byId = new Map(actions.map((action) => [action.id, action]));
  return common.flatMap((id) => {
    const action = byId.get(id);
    return action ? [{ action, blockedReason: bulkBlockReason(action) }] : [];
  });
}

/** The AI prefix, read from the labels (an AI label is its base name with the prefix in front). */
export function aiPrefixOf(labels: readonly Label[]): string {
  for (const label of labels) {
    if (label.is_ai && label.name.endsWith(label.base_name) && label.name.length > label.base_name.length) {
      return label.name.slice(0, label.name.length - label.base_name.length);
    }
  }
  return "?";
}

/** Why a new label name is not acceptable, or null (guide 9.5). The server has the last word. */
export function newLabelProblem(raw: string, labels: readonly Label[]): string | null {
  const name = raw.trim();
  if (!name) return "Enter a name.";
  if (name.length > 100) return "Names are at most 100 characters.";
  const prefix = aiPrefixOf(labels);
  if (name.startsWith(prefix)) return `Names can't start with ${prefix}. Only classification creates those labels.`;
  if (labels.some((label) => label.name.toLowerCase() === name.toLowerCase())) return "A label with that name already exists.";
  return null;
}
