import { useQueryClient } from "@tanstack/react-query";
import { createContext, useCallback, useContext, useEffect, useMemo, useRef, useState, type ReactNode } from "react";
import { ApiError, newIdempotencyKey, request, type ApiResult } from "@/api/client";
import { inboxQuery } from "@/api/hooks";
import { nextSeq, storeFetchedInbox } from "@/api/inbox-cache";
import { queryKeys } from "@/api/keys";
import type { Inbox, SyncProgress } from "@/api/models";
import { mailEpoch, saveAhead } from "@/cache/device-cache";
import { reloadOutdated, setSyncer, synced } from "@/cache/freshness";
import { dataSaverOn, getCacheSettings, useCacheSettings } from "@/cache/settings";
import { useToast } from "@/components/ui/toast";

/** Focus-triggered syncs happen at most this often (guide 5.5). */
export const FOCUS_SYNC_INTERVAL_MS = 30_000;
const MAX_SYNC_ROUNDS = 400;

export interface SyncApi {
  /** Sync with Gmail now. Repeats the request on 202 until it gets 200. While syncing, waits for that one. */
  sync: (options?: { full?: boolean }) => Promise<void>;
  syncing: boolean;
  progress: { done: number; total: number } | null;
}

/** Whether automatic sync may start for this reason, as chosen in Settings. */
function mayStartItself(reason: "onOpen" | "onReturn" | "everyMinutes"): boolean {
  const settings = getCacheSettings();
  if (settings.sync === "manual" || (settings.pauseOnDataSaver && dataSaverOn())) return false;
  return Boolean(settings[reason]);
}

const SyncContext = createContext<SyncApi | null>(null);

/**
 * Owns Sync for the whole app (off for people without the inbox). The Sync button always works. With automatic
 * sync, and as chosen in Settings, it also syncs on load, when the tab regains focus (at most every 30 seconds)
 * and every few minutes while the tab is visible. With manual sync, only a mailbox that was never synced is
 * synced on load. Each repeat after a 202 is a new request with a new Idempotency-Key.
 */
export function SyncProvider({ children, enabled = true }: { children: ReactNode; enabled?: boolean }) {
  const client = useQueryClient();
  const { toast } = useToast();
  const [syncing, setSyncing] = useState(false);
  const [progress, setProgress] = useState<SyncApi["progress"]>(null);
  const running = useRef<Promise<void> | null>(null);
  const lastStart = useRef(0);

  const run = useCallback(
    async (options?: { full?: boolean }) => {
      lastStart.current = Date.now();
      setSyncing(true);
      const epoch = mailEpoch();
      try {
        let from: { checkpoint?: string } = {};
        for (let round = 0; round < MAX_SYNC_ROUNDS; round++) {
          const seq = nextSeq();
          let result: ApiResult<Inbox | SyncProgress>;
          try {
            result = await request<Inbox | SyncProgress>("POST", "/api/sync", {
              body: { full: options?.full ?? false, ...from },
              idempotencyKey: newIdempotencyKey(),
            });
          } catch (error) {
            if (!(error instanceof ApiError && error.code === "mail_not_loaded") || from.checkpoint !== undefined) throw error;
            // The server has just started and keeps no copy: it goes on from where this browser was.
            from = { checkpoint: client.getQueryData<string>(queryKeys.checkpoint) ?? "" };
            continue;
          }
          from = {};
          if (result.status === 202) {
            setProgress((result.data as SyncProgress).progress);
            continue;
          }
          if (epoch !== mailEpoch()) break; // signed out meanwhile: this may be somebody else's inbox now
          const { checkpoint, ...inbox } = result.data as Inbox;
          storeFetchedInbox(client, inbox, seq);
          if (checkpoint) client.setQueryData<string>(queryKeys.checkpoint, checkpoint);
          synced();
          reloadOutdated(client);
          void saveAhead(client);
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
        running.current = null;
        setSyncing(false);
        setProgress(null);
        void client.invalidateQueries({ queryKey: queryKeys.status });
      }
    },
    [client, toast],
  );
  const sync = useCallback(
    async (options?: { full?: boolean }) => {
      if (enabled) await (running.current ??= run(options));
    },
    [enabled, run],
  );

  useEffect(() => {
    setSyncer(sync);
    return () => setSyncer(null);
  }, [sync]);

  useEffect(() => {
    // Deferred a tick so a StrictMode remount does not start two syncs.
    const timer = setTimeout(() => {
      if (mayStartItself("onOpen")) void sync();
      else if (enabled) {
        client.fetchQuery(inboxQuery(client)).then(
          (inbox) => (inbox.synced_at === null ? sync() : undefined),
          () => undefined, // the page says that the inbox did not load
        );
      }
    }, 0);
    return () => clearTimeout(timer);
  }, [client, enabled, sync]);

  useEffect(() => {
    const onFocus = () => {
      if (document.visibilityState === "hidden" || !mayStartItself("onReturn")) return;
      if (Date.now() - lastStart.current >= FOCUS_SYNC_INTERVAL_MS) void sync();
    };
    window.addEventListener("focus", onFocus);
    document.addEventListener("visibilitychange", onFocus);
    return () => {
      window.removeEventListener("focus", onFocus);
      document.removeEventListener("visibilitychange", onFocus);
    };
  }, [sync]);

  const { everyMinutes } = useCacheSettings();
  useEffect(() => {
    if (everyMinutes === 0) return;
    const timer = setInterval(() => {
      if (document.visibilityState !== "hidden" && mayStartItself("everyMinutes")) void sync();
    }, everyMinutes * 60_000);
    return () => clearInterval(timer);
  }, [everyMinutes, sync]);

  const value = useMemo(() => ({ sync, syncing, progress }), [sync, syncing, progress]);
  return <SyncContext.Provider value={value}>{children}</SyncContext.Provider>;
}

export function useSync(): SyncApi {
  const value = useContext(SyncContext);
  if (!value) throw new Error("useSync needs <SyncProvider>");
  return value;
}
