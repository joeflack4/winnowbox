/** Move one item by `delta` places. Returns the same array when it cannot move. */
export function moveItem<T>(items: readonly T[], from: number, delta: number): T[] {
  const to = from + delta;
  if (from < 0 || from >= items.length || to < 0 || to >= items.length || delta === 0) return [...items];
  const next = [...items];
  const [item] = next.splice(from, 1);
  next.splice(to, 0, item as T);
  return next;
}

/**
 * The section order to show: saved names that still exist, then labels the saved list does not
 * know yet (new labels), alphabetical. Names compare exactly.
 */
export function mergeOrder(saved: readonly string[], existing: readonly string[]): string[] {
  const known = new Set(existing);
  const kept = saved.filter((name, index) => known.has(name) && saved.indexOf(name) === index);
  const have = new Set(kept);
  const fresh = existing.filter((name) => !have.has(name)).sort((a, b) => a.localeCompare(b));
  return [...kept, ...fresh];
}

/** A label name problem (guide 9.5), or null when the name is fine. */
export function labelNameProblem(raw: string, existing: readonly string[], aiPrefix: string, current?: string): string | null {
  const name = raw.trim();
  if (name.length === 0) return "Type a name.";
  if (name.length > 100) return "Use 100 characters or fewer.";
  if (aiPrefix && name.startsWith(aiPrefix)) return `Names can't start with ${aiPrefix}. That is for the classifier.`;
  const lower = name.toLowerCase();
  if (existing.some((other) => other.toLowerCase() === lower && other !== current)) return "A label with that name already exists.";
  return null;
}
