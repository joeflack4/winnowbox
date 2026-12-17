import { useQuery, useQueryClient } from "@tanstack/react-query";
import { ExternalLink } from "lucide-react";
import { createContext, useCallback, useContext, useMemo, useRef, useState, type ReactNode } from "react";
import { api } from "@/api/client";
import { useActions, useDocumentVisible, useInbox, useRun } from "@/api/hooks";
import { setActiveRuns } from "@/api/inbox-cache";
import { queryKeys } from "@/api/keys";
import type { Action, Inbox, Run, RunStatus } from "@/api/models";
import { useCancelRun } from "@/api/mutations";
import { Badge, type BadgeProps } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import { Dialog } from "@/components/ui/dialog";
import { Spinner } from "@/components/ui/spinner";
import { useToast } from "@/components/ui/toast";

const STATUS_TEXT: Record<RunStatus, string> = {
  queued: "Queued",
  firing: "Starting",
  running: "Working",
  needs_input: "Needs your input",
  applying: "Applying",
  completed: "Done",
  failed: "Failed",
  unknown: "No answer yet",
  cancelled: "Cancelled",
};

const STATUS_TONE: Record<RunStatus, BadgeProps["tone"]> = {
  queued: "neutral",
  firing: "accent",
  running: "accent",
  needs_input: "warn",
  applying: "accent",
  completed: "ok",
  failed: "danger",
  unknown: "warn",
  cancelled: "neutral",
};

const IN_FLIGHT: ReadonlySet<RunStatus> = new Set(["queued", "firing", "running", "applying"]);

export const runStatusText = (status: RunStatus) => STATUS_TEXT[status];
export const isInFlight = (status: RunStatus) => IN_FLIGHT.has(status);

/** A readable name for a run: its action's label, or what kind of run it is. */
export function runTitle(run: Pick<Run, "action_id" | "kind" | "skill">, actions: readonly Action[] | undefined): string {
  const action = actions?.find((candidate) => candidate.id === run.action_id);
  if (action) return action.label;
  if (run.kind === "list_skills") return "Refresh skills";
  if (run.kind === "propose_skill_update") return "Send rules to Claude";
  return run.skill ?? "Claude run";
}

// ---- details dialog --------------------------------------------------------------------------

interface RunDetailsApi {
  /** Open the details view for a run. */
  openRun: (runId: string) => void;
}

const RunDetailsContext = createContext<RunDetailsApi | null>(null);

/** Hosts the run details dialog. Mounted once by the layout. */
export function RunDetailsProvider({ children }: { children: ReactNode }) {
  const [runId, setRunId] = useState<string | null>(null);
  const value = useMemo(() => ({ openRun: setRunId }), []);
  return (
    <RunDetailsContext.Provider value={value}>
      {children}
      {runId ? <RunDetailsDialog runId={runId} onClose={() => setRunId(null)} /> : null}
    </RunDetailsContext.Provider>
  );
}

export function useRunDetails(): RunDetailsApi {
  const value = useContext(RunDetailsContext);
  if (!value) throw new Error("useRunDetails needs <RunDetailsProvider>");
  return value;
}

function isHttpUrl(url: string): boolean {
  return /^https?:\/\//i.test(url);
}

function RunDetailsDialog({ runId, onClose }: { runId: string; onClose: () => void }) {
  const run = useRun(runId);
  const actions = useActions();
  const cancel = useCancelRun();
  const data = run.data;
  const title = data ? runTitle(data, actions.data) : "Run details";

  return (
    <Dialog open onOpenChange={(open) => !open && onClose()} title={title} description="What Claude is doing for this request.">
      {run.isPending ? (
        <p className="flex items-center gap-2 text-sm text-muted">
          <Spinner /> Loading
        </p>
      ) : run.isError || !data ? (
        <p className="text-sm text-danger">Couldn&rsquo;t load this run.</p>
      ) : (
        <div className="space-y-4 text-sm">
          <div className="flex flex-wrap items-center gap-2">
            <Badge tone={STATUS_TONE[data.status]}>
              {isInFlight(data.status) ? <Spinner className="size-3 text-current" /> : null}
              {STATUS_TEXT[data.status]}
            </Badge>
            <span className="text-muted">
              {data.thread_ids.length} {data.thread_ids.length === 1 ? "email" : "emails"}
            </span>
            {data.skill ? <code className="rounded bg-surface-3 px-1.5 py-0.5 font-mono text-xs text-muted">{data.skill}</code> : null}
          </div>

          {data.session_url && isHttpUrl(data.session_url) ? (
            <a
              href={data.session_url}
              target="_blank"
              rel="noopener noreferrer"
              className="inline-flex items-center gap-1.5 text-accent hover:underline"
            >
              Open the Claude session
              <ExternalLink aria-hidden className="size-3.5" />
            </a>
          ) : null}

          {data.question ? (
            <section aria-label="Question from Claude" className="rounded-xl border border-warn/30 bg-warn/10 p-3">
              <h3 className="mb-1 text-xs font-medium tracking-wide text-warn uppercase">Claude asks</h3>
              <p className="whitespace-pre-wrap text-text">{data.question}</p>
            </section>
          ) : null}

          {data.postings && data.postings.length > 0 ? (
            <section aria-label="Job postings">
              <h3 className="mb-1 text-xs font-medium tracking-wide text-muted uppercase">Postings</h3>
              <ol className="space-y-1.5">
                {data.postings.map((posting) => (
                  <li key={posting.number} className="flex gap-2">
                    <span className="w-5 shrink-0 text-right text-muted tabular-nums">{posting.number}.</span>
                    <span className="min-w-0">
                      <span className="text-text">{posting.title}</span>
                      {posting.company ? <span className="text-muted"> · {posting.company}</span> : null}
                      <span className="block truncate text-xs text-muted">
                        {isHttpUrl(posting.url) ? (
                          <a href={posting.url} target="_blank" rel="noopener noreferrer" className="hover:text-accent hover:underline">
                            {posting.url}
                          </a>
                        ) : (
                          posting.url
                        )}
                      </span>
                    </span>
                  </li>
                ))}
              </ol>
            </section>
          ) : null}

          {data.outcome ? (
            <section aria-label="Outcome">
              <h3 className="mb-1 text-xs font-medium tracking-wide text-muted uppercase">Outcome</h3>
              <p className="text-text tabular-nums">
                {data.outcome.applied} applied, {data.outcome.failed} failed, {data.outcome.skipped} skipped
              </p>
            </section>
          ) : null}

          {data.error ? (
            <section aria-label="Error" className="rounded-xl border border-danger/30 bg-danger/10 p-3 text-danger">
              {data.error.message}
            </section>
          ) : null}

          {isInFlight(data.status) || data.status === "needs_input" ? (
            <div className="flex items-center justify-between gap-3 border-t border-border pt-3">
              <p className="text-xs text-muted">Cancel stops waiting here. The Claude session may keep going.</p>
              <Button variant="ghost" size="sm" loading={cancel.isPending} onClick={() => cancel.mutate({ id: data.id })}>
                Stop waiting
              </Button>
            </div>
          ) : null}
        </div>
      )}
    </Dialog>
  );
}

// ---- polling ---------------------------------------------------------------------------------

/**
 * Polls `GET /api/runs?active=true` every few seconds, but only while some run is in flight and
 * the tab is visible. A run that leaves the list gets a toast and the inbox reloads.
 */
export function useRunPolling(): void {
  const client = useQueryClient();
  const { toast } = useToast();
  const { openRun } = useRunDetails();
  const inbox = useInbox();
  const visible = useDocumentVisible();
  const announced = useRef(new Set<string>());
  const pollable = (inbox.data?.active_runs ?? []).some((run) => run.status !== "needs_input");

  const announce = useCallback(
    async (runId: string, tag: "done" | "ask") => {
      const mark = `${runId}:${tag}`;
      if (announced.current.has(mark)) return;
      announced.current.add(mark);
      try {
        const run = await api.get<Run>(`/api/runs/${encodeURIComponent(runId)}`);
        client.setQueryData(queryKeys.run(runId), run);
        const actions = client.getQueryData<Action[]>(queryKeys.actions);
        const title = runTitle(run, actions);
        const details = { label: "Details", onClick: () => openRun(runId) };
        if (run.status === "completed") {
          const outcome = run.outcome ? `${run.outcome.applied} applied, ${run.outcome.failed} failed` : undefined;
          toast({ title: `${title} finished`, description: outcome, tone: run.outcome?.failed ? "info" : "ok", action: details });
        } else if (run.status === "needs_input") {
          toast({ title: `${title} needs your input`, tone: "info", action: details });
        } else if (run.status === "failed" || run.status === "unknown") {
          toast({
            title: run.status === "failed" ? `${title} failed` : `${title}: no answer yet`,
            description: run.error?.message,
            tone: "danger",
            action: details,
          });
        }
      } catch {
        // The run list is already refreshed; a missing toast is fine.
      }
    },
    [client, openRun, toast],
  );

  useQuery({
    queryKey: queryKeys.runsActive,
    enabled: pollable && visible,
    refetchInterval: 3000,
    staleTime: 0,
    gcTime: 0,
    queryFn: async () => {
      const runs = await api.get<Run[]>("/api/runs?active=true");
      const before = client.getQueryData<Inbox>(queryKeys.inbox)?.active_runs ?? [];
      setActiveRuns(client, runs);
      const gone = before.filter((old) => !runs.some((run) => run.id === old.id));
      const nowAsking = runs.filter(
        (run) => run.status === "needs_input" && before.some((old) => old.id === run.id && old.status !== "needs_input"),
      );
      if (gone.length > 0) void client.invalidateQueries({ queryKey: queryKeys.inbox });
      for (const run of gone) void announce(run.id, "done");
      for (const run of nowAsking) void announce(run.id, "ask");
      return runs;
    },
  });
}
