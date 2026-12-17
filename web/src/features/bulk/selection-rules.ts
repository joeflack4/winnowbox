import type { Action, Label, Section } from "@/api/models";
import type { BulkSelectionItem } from "@/features/inbox/slots";

/** Handlers the bar offers as its own buttons, or that make no sense for many emails at once. */
const NOT_IN_MENU = new Set<string>([
  "confirm_classification",
  "archive",
  "trash",
  "apply_to_jobs",
  "classify_all",
  "reply",
  "forward",
]);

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

/**
 * The skill actions every checked row allows: the intersection of the sections' `action_ids`, in the
 * first section's order, without the actions that have their own button, forced Apply to jobs
 * (one email only), and top-bar actions.
 */
export function bulkActions(
  items: readonly BulkSelectionItem[],
  sections: ReadonlyMap<string, Section>,
  actions: readonly Action[],
): Action[] {
  const keys = [...new Set(items.map((item) => item.sectionKey))];
  const lists = keys.map((key) => sections.get(key)?.action_ids ?? []);
  if (lists.length === 0) return [];
  const common = lists.reduce<string[]>((kept, next) => kept.filter((id) => next.includes(id)), [...(lists[0] ?? [])]);
  const byId = new Map(actions.map((action) => [action.id, action]));
  return common.flatMap((id) => {
    const action = byId.get(id);
    if (!action || action.kind !== "skill" || action.draft) return [];
    if (action.handler && NOT_IN_MENU.has(action.handler)) return [];
    if (action.key === "apply-to-jobs" || action.visibility.type === "top_bar") return [];
    return [action];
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
