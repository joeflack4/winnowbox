import { useCallback, useSyncExternalStore } from "react";

/** Which sections are collapsed, remembered per browser (guide 9.1). */
export const COLLAPSED_STORAGE_KEY = "winnowbox:collapsed-sections";

const listeners = new Set<() => void>();
let cached: { raw: string | null; value: ReadonlySet<string> } = { raw: null, value: new Set() };

function read(): ReadonlySet<string> {
  let raw: string | null = null;
  try {
    raw = window.localStorage.getItem(COLLAPSED_STORAGE_KEY);
  } catch {
    // storage blocked: nothing is remembered
  }
  if (raw === cached.raw) return cached.value;
  let value = new Set<string>();
  try {
    const parsed: unknown = raw ? JSON.parse(raw) : [];
    if (Array.isArray(parsed)) value = new Set(parsed.filter((item): item is string => typeof item === "string"));
  } catch {
    // a damaged value counts as empty
  }
  cached = { raw, value };
  return value;
}

function write(next: ReadonlySet<string>): void {
  const raw = JSON.stringify([...next]);
  try {
    window.localStorage.setItem(COLLAPSED_STORAGE_KEY, raw);
  } catch {
    // storage blocked: keep it for this page view only
  }
  cached = { raw, value: next };
  listeners.forEach((listener) => listener());
}

function subscribe(listener: () => void): () => void {
  listeners.add(listener);
  window.addEventListener("storage", listener);
  return () => {
    listeners.delete(listener);
    window.removeEventListener("storage", listener);
  };
}

/** Collapsed state of every section, plus a toggle. */
export function useCollapsedSections() {
  const collapsed = useSyncExternalStore(subscribe, read, () => new Set<string>());
  const toggle = useCallback((key: string) => {
    const next = new Set(read());
    if (next.has(key)) next.delete(key);
    else next.add(key);
    write(next);
  }, []);
  return { collapsed, toggle };
}
