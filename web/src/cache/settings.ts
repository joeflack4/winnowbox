import { useSyncExternalStore } from "react";

/**
 * What this browser keeps of the mail, and when it asks Gmail for news. These choices belong to the device,
 * so they live in the browser and are never sent to the server.
 */
export type Keep = "nothing" | "headers" | "contents";

export interface CacheSettings {
  /** `headers`: subjects, senders, dates and labels. `contents`: also the text and the attachment names. */
  keep: Keep;
  maxMb: number;
  /** After a sync, save the text of this many of the newest emails, so they open at once. 0 is none. */
  ahead: number;
  /** Opening a saved email asks Gmail again when the copy is older than this. 0 is every time. */
  recheckMinutes: number;
  sync: "auto" | "manual";
  /** Automatic only. */
  onOpen: boolean;
  onReturn: boolean;
  everyMinutes: number;
  pauseOnDataSaver: boolean;
  /** Before a change or a reply, sync first when the last sync is older than this. 0 is never. */
  checkBeforeMinutes: number;
}

export const DEFAULT_CACHE_SETTINGS: CacheSettings = {
  keep: "headers",
  maxMb: 50,
  ahead: 50,
  recheckMinutes: 0,
  sync: "auto",
  onOpen: true,
  onReturn: true,
  everyMinutes: 5,
  pauseOnDataSaver: true,
  checkBeforeMinutes: 15,
};

export const CACHE_CHOICES = {
  maxMb: [10, 25, 50, 100, 250],
  ahead: [0, 25, 50, 100],
  recheckMinutes: [0, 15, 60, 1440],
  everyMinutes: [0, 1, 5, 15, 30, 60],
  checkBeforeMinutes: [0, 5, 15, 60],
} as const;

export const CACHE_SETTINGS_KEY = "winnowbox:cache-settings";

const listeners = new Set<() => void>();
let cached: { raw: string | null; value: CacheSettings } = { raw: null, value: DEFAULT_CACHE_SETTINGS };

/** Only known choices count; anything else falls back to its default. */
export function parseCacheSettings(raw: string | null): CacheSettings {
  const value: CacheSettings = { ...DEFAULT_CACHE_SETTINGS };
  let saved: Record<string, unknown>;
  try {
    const parsed: unknown = raw ? JSON.parse(raw) : {};
    if (typeof parsed !== "object" || parsed === null) return value;
    saved = parsed as Record<string, unknown>;
  } catch {
    return value;
  }
  if (saved.keep === "nothing" || saved.keep === "headers" || saved.keep === "contents") value.keep = saved.keep;
  if (saved.sync === "auto" || saved.sync === "manual") value.sync = saved.sync;
  for (const key of ["maxMb", "ahead", "recheckMinutes", "everyMinutes", "checkBeforeMinutes"] as const) {
    const choice = saved[key];
    if (typeof choice === "number" && (CACHE_CHOICES[key] as readonly number[]).includes(choice)) value[key] = choice;
  }
  for (const key of ["onOpen", "onReturn", "pauseOnDataSaver"] as const) {
    const choice = saved[key];
    if (typeof choice === "boolean") value[key] = choice;
  }
  return value;
}

export function getCacheSettings(): CacheSettings {
  let raw: string | null;
  try {
    raw = window.localStorage.getItem(CACHE_SETTINGS_KEY);
  } catch {
    return cached.value; // storage blocked: what was chosen in this page view
  }
  if (raw !== cached.raw) cached = { raw, value: parseCacheSettings(raw) };
  return cached.value;
}

export function updateCacheSettings(patch: Partial<CacheSettings>): void {
  const value = { ...getCacheSettings(), ...patch };
  const raw = JSON.stringify(value);
  try {
    window.localStorage.setItem(CACHE_SETTINGS_KEY, raw);
  } catch {
    // storage blocked: keep it for this page view only
  }
  cached = { raw, value };
  listeners.forEach((listener) => listener());
}

export function subscribeCacheSettings(listener: () => void): () => void {
  listeners.add(listener);
  window.addEventListener("storage", listener);
  return () => {
    listeners.delete(listener);
    window.removeEventListener("storage", listener);
  };
}

export function useCacheSettings(): CacheSettings {
  return useSyncExternalStore(subscribeCacheSettings, getCacheSettings, () => DEFAULT_CACHE_SETTINGS);
}

/** Whether this browser can say that the person wants to save data (Chrome and Edge can). */
export function knowsDataSaver(): boolean {
  return typeof navigator !== "undefined" && "connection" in navigator;
}

export function dataSaverOn(): boolean {
  return (navigator as Navigator & { connection?: { saveData?: boolean } }).connection?.saveData === true;
}
