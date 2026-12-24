import { useQueryClient } from "@tanstack/react-query";
import { createContext, useCallback, useContext, useEffect, useMemo, useRef, useState, type ReactNode } from "react";
import { ApiError, newIdempotencyKey, request } from "@/api/client";
import { nextSeq, storeFetchedInbox } from "@/api/inbox-cache";
import { queryKeys } from "@/api/keys";
import type { Inbox, SyncProgress } from "@/api/models";
import { useToast } from "@/components/ui/toast";

/** Focus-triggered syncs happen at most this often (guide 5.5). */
export const FOCUS_SYNC_INTERVAL_MS = 30_000;
const MAX_SYNC_ROUNDS = 400;

export interface SyncApi {
  /** Sync with Gmail now. Repeats the request on 202 until it gets 200. Ignored while syncing. */
  sync: (options?: { full?: boolean }) => Promise<void>;
  syncing: boolean;
  progress: { done: number; total: number } | null;
}

const SyncContext = createContext<SyncApi | null>(null);

/**
 * Owns Sync for the whole app (off for people without the inbox): once on load, again when the tab regains focus (at most every 30
 * seconds), and whenever the Sync button is pressed. Each repeat after a 202 is a new request
 * with a new Idempotency-Key.
 */
export function SyncProvider({ children, enabled = true }: { children: ReactNode; enabled?: boolean }) {
  const client = useQueryClient();
  const { toast } = useToast();
  const [syncing, setSyncing] = useState(false);
  const [progress, setProgress] = useState<SyncApi["progress"]>(null);
  const running = useRef(false);
  const lastStart = useRef(0);

  const sync = useCallback(
    async (options?: { full?: boolean }) => {
      if (running.current || !enabled) return;
      running.current = true;
      lastStart.current = Date.now();
      setSyncing(true);
      try {
        for (let round = 0; round < MAX_SYNC_ROUNDS; round++) {
          const seq = nextSeq();
          const result = await request<Inbox | SyncProgress>("POST", "/api/sync", {
            body: { full: options?.full ?? false },
            idempotencyKey: newIdempotencyKey(),
          });
          if (result.status === 202) {
            setProgress((result.data as SyncProgress).progress);
            continue;
          }
          storeFetchedInbox(client, result.data as Inbox, seq);
          break;
        }
      } catch (error) {
        // Gmail not connected: the banner explains it, so stay quiet.
        if (!(error instanceof ApiError && (error.code === "gmail_unavailable" || error.code === "unauthorized"))) {
          toast({
            title: "Sync failed",
            description: error instanceof Error ? error.message : undefined,
            tone: "danger",
          });
        }
      } finally {
        running.current = false;
        setSyncing(false);
        setProgress(null);
        void client.invalidateQueries({ queryKey: queryKeys.status });
      }
    },
    [client, toast, enabled],
  );

  useEffect(() => {
    // Deferred a tick so a StrictMode remount does not start two syncs.
    const timer = setTimeout(() => void sync(), 0);
    return () => clearTimeout(timer);
  }, [sync]);

  useEffect(() => {
    const onFocus = () => {
      if (document.visibilityState === "hidden") return;
      if (Date.now() - lastStart.current >= FOCUS_SYNC_INTERVAL_MS) void sync();
    };
    window.addEventListener("focus", onFocus);
    document.addEventListener("visibilitychange", onFocus);
    return () => {
      window.removeEventListener("focus", onFocus);
      document.removeEventListener("visibilitychange", onFocus);
    };
  }, [sync]);

  const value = useMemo(() => ({ sync, syncing, progress }), [sync, syncing, progress]);
  return <SyncContext.Provider value={value}>{children}</SyncContext.Provider>;
}

export function useSync(): SyncApi {
  const value = useContext(SyncContext);
  if (!value) throw new Error("useSync needs <SyncProvider>");
  return value;
}
