import { useQuery, useQueryClient } from "@tanstack/react-query";
import { ExternalLink } from "lucide-react";
import { Link, useNavigate } from "react-router-dom";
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
import { seenAnswer, useFreshAnswer, useHeldAnswer } from "@/features/skills/held";
import { EXAMPLE_NOTE, NOT_KEPT, SkillAnswerView, subjectsOf } from "@/features/skills/SkillAnswerView";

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

const plural = (n: number, one: string, many: string) => `${n} ${n === 1 ? one : many}`;

export interface OutcomeWords {
  text: string;
  /** A classify run that left emails without a label: the page to improve the rules is worth a link. */
  linkToRules: boolean;
}

/** Whether a run is a classify run (by its action, or its skill name). */
export function isClassifyRun(run: Pick<Run, "action_id" | "skill">, actions: readonly Action[] | undefined): boolean {
  const handler = actions?.find((candidate) => candidate.id === run.action_id)?.handler;
  return handler === "classify" || handler === "classify_all" || (run.skill ?? "").startsWith("classify");
}

/** What a finished run did, in plain words instead of counters. Counts only: no message text is involved. */
export function outcomeWords(run: Pick<Run, "action_id" | "skill" | "outcome" | "answer" | "answer_not_kept">, actions: readonly Action[] | undefined): OutcomeWords | null {
  const outcome = run.outcome;
  if (!outcome) return null;
  if (run.answer_not_kept) return { text: NOT_KEPT, linkToRules: false };
  if (run.skill?.startsWith("winnowbox:")) return { text: run.answer?.example ? EXAMPLE_NOTE : "Your answer is ready.", linkToRules: false };
  const { applied, failed, skipped } = outcome;
  if (isClassifyRun(run, actions)) {
    const parts: string[] = [];
    if (applied > 0 && skipped > 0) parts.push(`${applied} labelled, ${skipped} had no fitting label.`);
    else if (applied > 0) parts.push(`${applied} labelled.`);
    else if (skipped > 0) parts.push(`No label fitted ${plural(skipped, "email", "emails")}. ${skipped === 1 ? "It stays" : "They stay"} in Uncategorized.`);
    if (failed > 0) parts.push(`${failed} could not be labelled.`);
    return { text: parts.join(" ") || "Nothing to label.", linkToRules: skipped > 0 };
  }
  const parts: string[] = [];
  if (applied > 0) parts.push(`Done for ${plural(applied, "email", "emails")}.`);
  if (skipped > 0) parts.push(`${plural(skipped, "email was", "emails were")} skipped.`);
  if (failed > 0) parts.push(`${plural(failed, "email", "emails")} could not be done.`);
  return { text: parts.join(" ") || "Nothing to do.", linkToRules: false };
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
  // A model's answer opens by itself: it is not saved, so this is the time to read it.
  const fresh = useFreshAnswer();
  const shown = fresh ?? runId;
  const close = () => {
    seenAnswer();
    setRunId(null);
  };
  return (
    <RunDetailsContext.Provider value={value}>
      {children}
      {shown ? <RunDetailsDialog runId={shown} onClose={close} /> : null}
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
  const words = data ? outcomeWords(data, actions.data) : null;
  const held = useHeldAnswer(runId);
  const answer = data?.answer ?? held?.answer;

  return (
    <Dialog open onOpenChange={(open) => !open && onClose()} title={title} description={data?.skill?.startsWith("winnowbox:") ? "What your skill answered." : "What Claude is doing for this request."}>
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

          {answer ? (
            <section aria-label="Answer">
              <h3 className="mb-1 text-xs font-medium tracking-wide text-muted uppercase">Answer</h3>
              {data.answer_not_kept ? <p className="mb-2 text-xs text-muted">{NOT_KEPT}</p> : null}
              <SkillAnswerView answer={answer} subjects={held?.subjects ?? subjectsOf(data)} />
            </section>
          ) : null}

          {data.outcome && !answer ? (
            <section aria-label="Outcome">
              <h3 className="mb-1 text-xs font-medium tracking-wide text-muted uppercase">Outcome</h3>
              <p className="text-text">{words?.text}</p>
              {words?.linkToRules ? (
                <p className="mt-1">
                  <Link to="/classification" onClick={onClose} className="text-accent hover:underline">
                    Describe your labels on the Classification page
                  </Link>{" "}
                  to help Claude choose.
                </p>
              ) : null}
            </section>
          ) : null}

          {data.error ? (
            <section aria-label="Error" className="rounded-xl border border-danger/30 bg-danger/10 p-3 text-danger">
              {data.error.message}
            </section>
          ) : null}

          {(isInFlight(data.status) || data.status === "needs_input") && !data.skill?.startsWith("winnowbox:") ? (
            <div className="flex items-center justify-between gap-3 border-t border-border pt-3">
              <p className="text-xs text-muted">
                {data.status === "queued" ? "Not sent to Claude yet. Stop waiting removes it from the queue." : "Cancel stops waiting here. The Claude session may keep going."}
              </p>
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
  const navigate = useNavigate();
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
          const words = outcomeWords(run, actions);
          toast({
            title: `${title} finished`,
            description: words?.text,
            tone: run.outcome?.failed || words?.linkToRules ? "info" : "ok",
            action: words?.linkToRules ? { label: "Classification", onClick: () => navigate("/classification") } : details,
          });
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
    [client, navigate, openRun, toast],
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
