import { useSyncExternalStore } from "react";

/**
 * How this browser reaches the model on this computer. It belongs to the computer, so it is kept here and never
 * sent to Winnowbox. A key for the local server is kept apart, and erased on sign-out.
 */
export type LocalKind = "ollama" | "lmstudio" | "openai";

export interface LocalConfig {
  kind: LocalKind;
  port: number;
  model: string;
}

export const KINDS: Record<LocalKind, { name: string; port: number }> = {
  ollama: { name: "Ollama", port: 11434 },
  lmstudio: { name: "LM Studio", port: 1234 },
  openai: { name: "Another OpenAI-style server", port: 8080 },
};

export const CONFIG_KEY = "winnowbox:local-ai";
export const SECRET_KEY = "winnowbox:local-ai-key";
export const SUGGESTED_MODEL = "qwen3.5:4b";

export const validPort = (port: unknown): port is number => typeof port === "number" && Number.isInteger(port) && port >= 1024 && port <= 65535;

const listeners = new Set<() => void>();
const changed = () => listeners.forEach((listener) => listener());
let cached: { raw: string | null; value: LocalConfig | null } = { raw: null, value: null };

function parse(raw: string | null): LocalConfig | null {
  try {
    const saved = JSON.parse(raw ?? "null") as Partial<LocalConfig> | null;
    if (!saved || !saved.kind || !(saved.kind in KINDS) || !validPort(saved.port) || typeof saved.model !== "string" || !saved.model) return null;
    return { kind: saved.kind, port: saved.port, model: saved.model };
  } catch {
    return null;
  }
}

function read(key: string): string | null {
  try {
    return window.localStorage.getItem(key);
  } catch {
    return null; // storage blocked
  }
}

export function getLocalConfig(): LocalConfig | null {
  const raw = read(CONFIG_KEY);
  if (raw !== cached.raw) cached = { raw, value: parse(raw) };
  return cached.value;
}

export const getLocalKey = (): string => read(SECRET_KEY) ?? "";

export function saveLocal(config: LocalConfig, key: string): void {
  try {
    window.localStorage.setItem(CONFIG_KEY, JSON.stringify(config));
    if (key) window.localStorage.setItem(SECRET_KEY, key);
    else window.localStorage.removeItem(SECRET_KEY);
  } catch {
    // storage blocked: nothing is kept, and a run says that nothing is set up
  }
  changed();
}

export function forgetLocalKey(): void {
  try {
    window.localStorage.removeItem(SECRET_KEY);
  } catch {
    // storage blocked: there is none
  }
}

export const useLocalConfig = () =>
  useSyncExternalStore(
    (listener) => {
      listeners.add(listener);
      return () => void listeners.delete(listener);
    },
    getLocalConfig,
    () => null,
  );

/** What ``RunsStarted.ai`` and the status say when a model on this computer answers (``LOCAL_LABEL`` in app/ai/local.py). */
export const LOCAL_AI = "own:Your computer";

const PACE_KEY = "winnowbox:local-ai-classify-ms";

/** How long one Classify request to this computer took lately, to say roughly how long the next ones will. */
export function classifyPace(): number | null {
  const ms = Number(read(PACE_KEY));
  return ms > 0 ? ms : null;
}

export function saveClassifyPace(ms: number): void {
  try {
    window.localStorage.setItem(PACE_KEY, String(Math.round(ms)));
  } catch {
    // storage blocked: no estimate next time
  }
}

export const roughTime = (ms: number) => (ms < 60_000 ? "less than a minute" : `about ${Math.round(ms / 60_000)} min`);
/** For a phone's header. */
export const shortTime = (ms: number) => `${Math.max(1, Math.round(ms / 60_000))}m`;
