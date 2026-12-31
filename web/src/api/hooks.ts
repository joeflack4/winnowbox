import { queryOptions, useQuery, useQueryClient, type QueryClient } from "@tanstack/react-query";
import { useEffect, useState, useSyncExternalStore } from "react";
import { eraseSavedMail, lastSession, mailEpoch, restoreThread, sessionConfirmed } from "@/cache/device-cache";
import { syncNow } from "@/cache/freshness";
import { useCacheSettings } from "@/cache/settings";
import { ApiError, api, setCsrfToken } from "./client";
import { mergeFetchedInbox, nextSeq } from "./inbox-cache";
import { queryKeys } from "./keys";
import { resetDrafts } from "@/features/thread/drafts";
import { forgetAnswers } from "@/features/skills/held";
import { forgetHelpChat } from "@/features/help/chat";
import type {
  Action,
  Classification,
  Inbox,
  Label,
  PipelineStep,
  PublicConfig,
  Run,
  SessionInfo,
  Settings,
  SkillList,
  Status,
  ThreadDetail,
} from "./models";

/**
 * The signed-in session. A 401 here means "go to login". Also stores the CSRF token. When the answer is for
 * another person than before (they signed in elsewhere in this browser), everything cached is thrown away.
 */
export function sessionQuery(client: QueryClient) {
  return queryOptions({
    queryKey: queryKeys.session,
    queryFn: async () => {
      let epoch = mailEpoch();
      const session = await api.get<SessionInfo>("/api/session").catch((error: unknown) => {
        if (error instanceof ApiError && error.status === 401) forgetAnswers(); // the session ended
        throw error;
      });
      setCsrfToken(session.csrf_token);
      const before = client.getQueryData<SessionInfo>(queryKeys.session) ?? lastSession();
      // Another mailbox counts like another person: another tab may have connected or disconnected Gmail.
      const other = before && (before.user.email !== session.user.email || (before.mailbox_id ?? null) !== session.mailbox_id);
      if (other) {
        resetDrafts();
        forgetAnswers();
        forgetHelpChat();
        await eraseSavedMail();
        epoch = mailEpoch();
        forgetHelpChat(); // again: the robot may have saved the old chat while the mail was being erased
        void client.resetQueries({ predicate: (query) => query.queryKey[0] !== queryKeys.session[0] });
      }
      sessionConfirmed(epoch);
      return session;
    },
    staleTime: 5 * 60_000,
    retry: false,
  });
}

/** Until the server answers, this is the person it last confirmed in this browser (when mail is saved here). */
export function useSession() {
  return useQuery({ ...sessionQuery(useQueryClient()), placeholderData: lastSession });
}

/** Gmail and Claude connection state, for banners and for disabling skill actions. */
export function useStatus() {
  return useQuery({
    queryKey: queryKeys.status,
    queryFn: () => api.get<Status>("/api/status"),
    staleTime: 30_000,
  });
}

/** True when skill actions can run (a connected or demo runner). */
export function isRunnerReady(status: Status | undefined): boolean {
  return status?.runner.state === "connected" || status?.runner.state === "demo";
}

/**
 * Why a skill action on chosen emails can't run, or nothing. Classify may run on the AI the person chose, which
 * needs no Claude; everything else needs the runner (`runnerOff` says so).
 */
export function skillOffReason(
  action: Pick<Action, "kind" | "handler">,
  runnerReady: boolean,
  classify: Status["classify"],
  runnerOff: string,
): string | undefined {
  if (action.kind !== "skill") return undefined;
  if (action.handler === "classify" && classify && classify.by !== "default") return classify.reason ?? undefined;
  return runnerReady ? undefined : runnerOff;
}

/** The cached inbox. Answers merge through the guard in `inbox-cache`, never straight in. */
export function inboxQuery(client: QueryClient) {
  return queryOptions({
    queryKey: queryKeys.inbox,
    queryFn: async () => {
      const seq = nextSeq();
      try {
        return mergeFetchedInbox(client, await api.get<Inbox>("/api/inbox"), seq);
      } catch (error) {
        if (!(error instanceof ApiError && error.code === "mail_not_loaded")) throw error;
        // The server has just started and keeps no copy. On opening the app the saved inbox does until a sync that
        // the person's choices start; otherwise sync now, which puts the inbox in place.
        const restored = client.getQueryState<Inbox>(queryKeys.inbox);
        if (!restored?.data || restored.dataUpdatedAt !== 0) await syncNow();
        const inbox = client.getQueryData<Inbox>(queryKeys.inbox);
        if (!inbox) throw error;
        return inbox;
      }
    },
    staleTime: 15_000,
  });
}

export function useInbox() {
  return useQuery(inboxQuery(useQueryClient()));
}

/** Every action, drafts and forced ones included, in the server's order. */
export function useActions() {
  return useQuery({ queryKey: queryKeys.actions, queryFn: () => api.get<Action[]>("/api/actions"), staleTime: 60_000 });
}

export function useLabels() {
  return useQuery({ queryKey: queryKeys.labels, queryFn: () => api.get<Label[]>("/api/labels"), staleTime: 30_000 });
}

/**
 * A thread's messages, read from Gmail on demand; the page does not keep them long. When the text is saved on
 * this device, the saved copy shows at once and Gmail is asked again as often as the person chose, and always
 * when the inbox shows a newer message than the copy has.
 */
export function useThreadDetail(threadId: string | null) {
  const client = useQueryClient();
  const { keep, recheckMinutes } = useCacheSettings();
  const saves = keep === "contents";
  const [looked, setLooked] = useState<string | null>(null);
  useEffect(() => {
    if (!saves || threadId === null) return;
    let current = true;
    void restoreThread(client, threadId).finally(() => current && setLooked(threadId));
    return () => {
      current = false;
    };
  }, [client, saves, threadId]);
  return useQuery({
    queryKey: queryKeys.thread(threadId ?? ""),
    queryFn: () => api.get<ThreadDetail>(`/api/threads/${encodeURIComponent(threadId ?? "")}`),
    enabled: threadId !== null && (!saves || looked === threadId),
    gcTime: 30_000,
    staleTime: (query) => {
      const row = client.getQueryData<Inbox>(queryKeys.inbox)?.threads[threadId ?? ""];
      return saves && row && row.last_date === query.state.data?.last_date ? recheckMinutes * 60_000 : 0;
    },
  });
}

export function usePipelineSteps() {
  return useQuery({
    queryKey: queryKeys.pipelineSteps,
    queryFn: () => api.get<PipelineStep[]>("/api/pipeline-steps"),
    staleTime: 5 * 60_000,
  });
}

export function useSkills() {
  return useQuery({ queryKey: queryKeys.skills, queryFn: () => api.get<SkillList>("/api/skills") });
}

export function useSettings() {
  return useQuery({ queryKey: queryKeys.settings, queryFn: () => api.get<Settings>("/api/settings") });
}

export function useClassification() {
  return useQuery({ queryKey: queryKeys.classification, queryFn: () => api.get<Classification>("/api/classification") });
}

/** One run, for the details view. Polls while it is in flight and the tab is visible. */
export function useRun(runId: string | null) {
  const visible = useDocumentVisible();
  return useQuery({
    queryKey: queryKeys.run(runId ?? ""),
    queryFn: () => api.get<Run>(`/api/runs/${encodeURIComponent(runId ?? "")}`),
    enabled: runId !== null,
    refetchInterval: (query) => {
      const status = query.state.data?.status;
      const inFlight = status === "queued" || status === "firing" || status === "running" || status === "applying";
      return inFlight && visible ? 3000 : false;
    },
    staleTime: 0,
  });
}

/** The newest runs, for the Runs page. Polls every 3 seconds while any run is in flight and the tab is visible. */
export function useRuns() {
  const visible = useDocumentVisible();
  return useQuery({
    queryKey: queryKeys.runsAll,
    queryFn: () => api.get<Run[]>("/api/runs"),
    refetchInterval: (query) => {
      const inFlight = (query.state.data ?? []).some((run) => ["queued", "firing", "running", "applying"].includes(run.status));
      return inFlight && visible ? 3000 : false;
    },
    staleTime: 0,
  });
}

function subscribeVisibility(listener: () => void): () => void {
  document.addEventListener("visibilitychange", listener);
  return () => document.removeEventListener("visibilitychange", listener);
}

/** Whether the tab is visible. Polling stops while it is hidden. */
export function useDocumentVisible(): boolean {
  return useSyncExternalStore(
    subscribeVisibility,
    () => document.visibilityState !== "hidden",
    () => true,
  );
}

/** What the signed-out pages need: whether new people may sign up. */
export function usePublicConfig() {
  return useQuery({ queryKey: queryKeys.publicConfig, queryFn: () => api.get<PublicConfig>("/api/public-config"), staleTime: 60_000 });
}
