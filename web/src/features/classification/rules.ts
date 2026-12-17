import type { Classification, ClassificationInput, Label } from "@/api/models";

/** One category as it is typed: keywords on one line, examples one per line. */
export interface CategoryDraft {
  description: string;
  keywords: string;
  examples: string;
}

export interface RulesDraft {
  general: string;
  archiveDone: boolean;
  allowNewLabels: boolean;
  categories: Record<string, CategoryDraft>;
}

export const EMPTY_CATEGORY: CategoryDraft = { description: "", keywords: "", examples: "" };

/** Base label names (no AI prefix, groups only) the owner can write rules for. */
export function baseLabelNames(labels: readonly Label[]): string[] {
  return labels.filter((label) => !label.is_ai && label.groupable).map((label) => label.name);
}

/** Every category to show: each base label, then any saved category whose label is gone. */
export function categoryNames(labelNames: readonly string[], saved: Classification["categories"]): string[] {
  const names = [...labelNames];
  for (const category of saved) if (!names.includes(category.label)) names.push(category.label);
  return names;
}

export function draftFrom(data: ClassificationInput): RulesDraft {
  return {
    general: data.general,
    archiveDone: data.archive_done,
    allowNewLabels: data.allow_new_labels,
    categories: Object.fromEntries(
      data.categories.map((category) => [
        category.label,
        { description: category.description, keywords: category.keywords.join(", "), examples: category.examples.join("\n") },
      ]),
    ),
  };
}

const splitKeywords = (text: string) => text.split(/[,\n]/).map((word) => word.trim()).filter(Boolean);
const splitExamples = (text: string) => text.split("\n").map((line) => line.trim()).filter(Boolean);

/** What to send: categories with nothing written are left out. */
export function toInput(draft: RulesDraft, names: readonly string[]): ClassificationInput {
  const categories = names.flatMap((label) => {
    const entry = draft.categories[label] ?? EMPTY_CATEGORY;
    const description = entry.description.trim();
    const keywords = splitKeywords(entry.keywords);
    const examples = splitExamples(entry.examples);
    return description || keywords.length || examples.length ? [{ label, description, keywords, examples }] : [];
  });
  return { general: draft.general, categories, archive_done: draft.archiveDone, allow_new_labels: draft.allowNewLabels };
}

/** Limits the server enforces, checked here so the owner sees them before saving. */
export function problemsIn(input: ClassificationInput): string[] {
  const problems: string[] = [];
  if (input.general.length > 8000) problems.push("General instructions are over 8000 characters.");
  if (input.categories.length > 100) problems.push("There are more than 100 categories.");
  for (const category of input.categories) {
    if (category.description.length > 1000) problems.push(`${category.label}: the description is over 1000 characters.`);
    if (category.keywords.length > 50) problems.push(`${category.label}: use 50 keywords or fewer.`);
    if (category.keywords.some((word) => word.length > 100)) problems.push(`${category.label}: a keyword is over 100 characters.`);
    if (category.examples.length > 20) problems.push(`${category.label}: use 20 examples or fewer.`);
    if (category.examples.some((example) => example.length > 500)) problems.push(`${category.label}: an example is over 500 characters.`);
  }
  return problems;
}
