import { useInfiniteQuery, useQuery, useQueryClient, type QueryClient } from "@tanstack/react-query";
import { useCallback, useEffect, useRef, useState } from "react";
import { api, newIdempotencyKey } from "@/api/client";
import { queryKeys } from "@/api/keys";
import type {
  ApprovalList,
  DecideResult,
  FreshStartOverview,
  FreshStartRun,
  Proposal,
  ProposalPage,
  ProposalStatus,
  ProposalText,
  UndoResult,
} from "@/api/models";
import { errorMessage } from "@/api/mutations";
import { localStep } from "@/features/local-ai/jobs";
import { useToast } from "@/components/ui/toast";
import { isReading, leftOut, plural } from "./words";

const DECIDE_AT_ONCE = 100;
const base = "/api/fresh-start/runs";

export function useOverview() {
  return useQuery({ queryKey: queryKeys.freshStart, queryFn: () => api.get<FreshStartOverview>("/api/fresh-start"), staleTime: 0 });
}

/** Show a newer state of the run. A run that was stopped stays stopped, whatever a late answer says. */
export function storeRun(client: QueryClient, run: FreshStartRun): void {
  client.setQueryData<FreshStartOverview>(queryKeys.freshStart, (old) =>
    old && old.latest_run?.id === run.id && old.latest_run.status !== "cancelled" ? { ...old, latest_run: run } : old,
  );
}

/** The `step` call in flight for each run. It outlives the page, so there are never two at once. */
const inFlight = new WeakMap<QueryClient, Map<string, Promise<FreshStartRun>>>();

function stepOnce(client: QueryClient, runId: string): Promise<FreshStartRun> {
  const calls = inFlight.get(client) ?? new Map<string, Promise<FreshStartRun>>();
  inFlight.set(client, calls);
  let call = calls.get(runId);
  if (!call) {
    call = api.post<FreshStartRun>(`${base}/${runId}/step`, undefined, { idempotencyKey: newIdempotencyKey() }).finally(() => calls.delete(runId));
    calls.set(runId, call);
  }
  return call;
}

/** Keeps a run going by calling `step` again and again, for as long as this page is open. */
export function useRunDriver() {
  const client = useQueryClient();
  const [driving, setDriving] = useState(false);
  const [problem, setProblem] = useState<string | null>(null);
  const open = useRef(true);
  const looping = useRef(false);
  const stopped = useRef(false);
  /** Stops a request to the model on this computer. */
  const local = useRef<AbortController | null>(null);

  useEffect(() => {
    open.current = true;
    return () => {
      open.current = false;
      local.current?.abort();
    };
  }, []);

  const drive = useCallback(
    async (runId: string) => {
      if (looping.current) return;
      looping.current = true;
      stopped.current = false;
      setDriving(true);
      setProblem(null);
      let last = "";
      try {
        while (open.current && !stopped.current) {
          let run: FreshStartRun;
          if (client.getQueryData<FreshStartOverview>(queryKeys.freshStart)?.local_ai) {
            local.current = new AbortController();
            const step = await localStep(runId, local.current.signal);
            run = step.run;
            if (step.problem) {
              storeRun(client, run);
              setProblem(step.problem);
              break;
            }
          } else run = await stepOnce(client, runId);
          storeRun(client, run);
          void client.invalidateQueries({ queryKey: queryKeys.proposals(runId) });
          if (!isReading(run)) break;
          // Nothing moved: another call holds the run. Wait a moment before asking again.
          const mark = `${run.status} ${run.total} ${run.pass1_done} ${run.pass2_done}`;
          if (mark === last) await new Promise((resolve) => setTimeout(resolve, 1500));
          last = mark;
        }
      } catch (error) {
        setProblem(errorMessage(error));
      } finally {
        looping.current = false;
        setDriving(false);
        void client.invalidateQueries({ queryKey: queryKeys.freshStart });
      }
    },
    [client],
  );

  const stop = useCallback(() => {
    stopped.current = true;
    local.current?.abort();
  }, []);

  return { driving, problem, drive, stop };
}

function pageUrl(runId: string, status: ProposalStatus, label: string | null, cursor: string | null): string {
  const query = new URLSearchParams({ status });
  if (label !== null) query.set("label", label);
  if (cursor !== null) query.set("cursor", cursor);
  return `${base}/${runId}/proposals?${query.toString()}`;
}

/** One list of suggestions, 100 at a time. */
export function useProposals(runId: string, status: ProposalStatus, label: string | null = null, enabled = true) {
  return useInfiniteQuery({
    queryKey: [...queryKeys.proposals(runId), status, label],
    queryFn: ({ pageParam }) => api.get<ProposalPage>(pageUrl(runId, status, label, pageParam)),
    initialPageParam: null as string | null,
    getNextPageParam: (page) => page.next_cursor,
    enabled,
  });
}

/** The text pass 2 sent to the model, read again from the mailbox. Only asked for when the person wants to see it. */
export function useReadText(runId: string, proposalId: string, enabled: boolean) {
  return useQuery({
    queryKey: [...queryKeys.proposals(runId), "text", proposalId],
    queryFn: () => api.get<ProposalText>(`${base}/${runId}/proposals/${proposalId}/text`),
    enabled,
    staleTime: Infinity,
    retry: false,
  });
}

/** Every suggestion of a list, page after page. */
export async function fetchAllProposals(runId: string, status: ProposalStatus, label: string | null = null): Promise<Proposal[]> {
  const items: Proposal[] = [];
  let cursor: string | null = null;
  do {
    const page: ProposalPage = await api.get<ProposalPage>(pageUrl(runId, status, label, cursor));
    items.push(...page.items);
    cursor = page.next_cursor;
  } while (cursor !== null);
  return items;
}

export function useAllWaiting(runId: string, status: "proposed" | "unclear") {
  return useQuery({ queryKey: [...queryKeys.proposals(runId), "all", status], queryFn: () => fetchAllProposals(runId, status) });
}

/** The approvals that can still be undone. */
export function useApprovals(runId: string) {
  return useQuery({ queryKey: [...queryKeys.proposals(runId), "approvals"], queryFn: () => api.get<ApprovalList>(`${base}/${runId}/approvals`) });
}

export interface DecideOptions {
  /** Instead of the suggested label. */
  label?: string;
  /** The person picked this one email, looking at it. Never set for "Approve all": flagged emails need it. */
  checked?: boolean;
}

export interface Decider {
  /** A change is on its way; nothing else can be approved meanwhile. */
  busy: boolean;
  /** Shown for large approvals. */
  progress: { done: number; total: number } | null;
  /** Why an email could not be changed, by suggestion id. */
  errors: ReadonlyMap<string, string>;
  /** `ids` may be a function, to look them all up first. */
  decide: (ids: readonly string[] | (() => Promise<string[]>), decision: "approve" | "reject", options?: DecideOptions) => Promise<void>;
  /** One label for everything waiting from the sender of this suggestion. Flagged emails are left out. */
  decideSender: (proposalId: string, label: string) => Promise<void>;
  /** Take back what one approval changed. */
  undo: (approvalId: string) => Promise<void>;
}

/** What a change did, collected over its requests. */
interface Tally {
  done: number;
  failed: number;
  firstError: string;
  created: string[];
  others: number;
  leftOut: number;
  /** Labelled, but left in the inbox. */
  notes: string[];
}

/** Approve, reject or undo, at most 100 emails in one request. With `archive`, approving also archives. */
export function useDecider(runId: string, archive = false): Decider {
  const client = useQueryClient();
  const { toast } = useToast();
  const [busy, setBusy] = useState(false);
  const [progress, setProgress] = useState<Decider["progress"]>(null);
  const [errors, setErrors] = useState<ReadonlyMap<string, string>>(new Map());
  const running = useRef(false);

  const add = (tally: Tally, results: DecideResult["results"]) => {
    for (const result of results) {
      if (result.error) {
        tally.failed += 1;
        tally.firstError ||= result.error;
      } else tally.done += 1;
      if (result.note) tally.notes.push(result.note);
    }
    setErrors((old) => {
      const next = new Map(old);
      for (const result of results) {
        if (result.error) next.set(result.proposal_id, result.error);
        else next.delete(result.proposal_id);
      }
      return next;
    });
  };

  const change = async (work: (tally: Tally) => Promise<void>, title: (tally: Tally) => string) => {
    if (running.current) return;
    running.current = true;
    setBusy(true);
    const tally: Tally = { done: 0, failed: 0, firstError: "", created: [], others: 0, leftOut: 0, notes: [] };
    try {
      await work(tally);
      const said = [
        tally.created.length ? `Created the ${tally.created.length === 1 ? "label" : "labels"} ${tally.created.join(", ")}.` : "",
        tally.others ? `${plural(tally.others, "other suggestion")} from the same sender changed too.` : "",
        tally.leftOut ? leftOut(tally.leftOut) : "",
        tally.notes.length ? `${plural(tally.notes.length)} stayed in your inbox: a newer message arrived.` : "",
      ];
      if (tally.done > 0) toast({ title: title(tally), description: said.filter(Boolean).join(" ") || undefined, tone: "ok" });
      if (tally.failed > 0) toast({ title: `${plural(tally.failed)} not changed`, description: tally.firstError, tone: "danger" });
    } catch (error) {
      toast({ title: "Couldn't do that", description: errorMessage(error), tone: "danger" });
    } finally {
      // Labels, counts and lists all changed. Waiting for them keeps the buttons off until the page is right.
      await Promise.all([
        client.invalidateQueries({ queryKey: queryKeys.proposals(runId) }),
        client.invalidateQueries({ queryKey: queryKeys.freshStart }),
      ]).catch(() => undefined);
      void client.invalidateQueries({ queryKey: queryKeys.inbox });
      void client.invalidateQueries({ queryKey: queryKeys.labels });
      running.current = false;
      setProgress(null);
      setBusy(false);
    }
  };

  const post = <T>(path: string, body?: object) => api.post<T>(`${base}/${runId}/${path}`, body, { idempotencyKey: newIdempotencyKey() });
  const labelled = (tally: Tally) => `${archive && !tally.notes.length ? "Labelled and archived" : "Labelled"} ${plural(tally.done)}`;

  const decide: Decider["decide"] = (ids, decision, { label, checked } = {}) =>
    change(
      async (tally) => {
        const list = typeof ids === "function" ? await ids() : ids;
        // However many requests it takes, it is one approval, and is undone as one.
        const approval = decision === "approve" ? { approval_id: newIdempotencyKey(), archive } : {};
        for (let at = 0; at < list.length; at += DECIDE_AT_ONCE) {
          if (list.length > DECIDE_AT_ONCE) setProgress({ done: at, total: list.length });
          const items = list.slice(at, at + DECIDE_AT_ONCE).map((id) => ({ proposal_id: id, ...(label ? { label } : {}), ...(checked && list.length === 1 ? { checked } : {}) }));
          const answer = await post<DecideResult>("decide", { decision, items, ...approval });
          tally.created.push(...answer.created_labels);
          tally.others += answer.reproposed;
          add(tally, answer.results);
        }
      },
      (tally) => (decision === "approve" ? labelled(tally) : `Rejected ${plural(tally.done, "suggestion")}`),
    );

  const decideSender: Decider["decideSender"] = (proposalId, label) =>
    change(async (tally) => {
      const approval_id = newIdempotencyKey();
      let more = true;
      while (more) {
        const before = tally.done;
        const answer = await post<DecideResult>("sender", { proposal_id: proposalId, label, archive, approval_id });
        tally.created.push(...answer.created_labels);
        tally.others += answer.reproposed;
        tally.leftOut = answer.left_out;
        add(tally, answer.results);
        more = answer.remaining > 0 && tally.done > before;
      }
    }, labelled);

  const undo: Decider["undo"] = (approvalId) =>
    change(
      async (tally) => {
        let more = true;
        while (more) {
          const before = tally.done;
          const answer = await post<UndoResult>(`approvals/${approvalId}/undo`);
          add(tally, answer.results);
          more = answer.remaining > 0 && tally.done > before;
        }
      },
      (tally) => `Undone for ${plural(tally.done)}`,
    );

  return { busy, progress, errors, decide, decideSender, undo };
}
