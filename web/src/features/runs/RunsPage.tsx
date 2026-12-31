import { ChevronDown, ChevronRight, Copy, ExternalLink } from "lucide-react";
import { useState } from "react";
import { Link } from "react-router-dom";
import { useActions, useInbox, useRuns } from "@/api/hooks";
import { useCancelRun, useRunAction } from "@/api/mutations";
import type { Action, Run, RunStatus } from "@/api/models";
import { Badge, type BadgeProps } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import { Spinner } from "@/components/ui/spinner";
import { useToast } from "@/components/ui/toast";
import { runStartedToast } from "@/features/inbox/commands";
import { isInFlight, outcomeWords, runTitle } from "@/features/inbox/runs";
import { Gate, PageHeader } from "@/features/settings/parts";
import { useHeldAnswer } from "@/features/skills/held";
import { NOT_KEPT, SkillAnswerView } from "@/features/skills/SkillAnswerView";

/** The three states the owner cares about. `needs_input` still counts as in progress: Claude is waiting for an answer. */
type Simple = "in_progress" | "failed" | "succeeded";

export function simpleStatus(status: RunStatus): Simple {
  if (status === "completed") return "succeeded";
  if (status === "failed" || status === "unknown" || status === "cancelled") return "failed";
  return "in_progress";
}

const SIMPLE_TEXT: Record<Simple, string> = { in_progress: "In progress", failed: "Failed", succeeded: "Succeeded" };
const SIMPLE_TONE: Record<Simple, BadgeProps["tone"]> = { in_progress: "accent", failed: "danger", succeeded: "ok" };
/** More detail next to the badge when the plain word is not the whole story. */
const DETAIL: Partial<Record<RunStatus, string>> = {
  queued: "Waiting for its turn. It has not been sent to Claude yet.",
  needs_input: "Claude is waiting for your answer",
  unknown: "No answer came back in time",
  cancelled: "Cancelled",
};

const when = (iso: string) => new Date(iso).toLocaleString([], { month: "short", day: "numeric", hour: "numeric", minute: "2-digit", second: "2-digit" });

function duration(run: Run): string | null {
  if (!run.finished_at) return null;
  const seconds = Math.max(0, Math.round((new Date(run.finished_at).getTime() - new Date(run.created_at).getTime()) / 1000));
  return seconds < 60 ? `${seconds}s` : `${Math.floor(seconds / 60)}m ${seconds % 60}s`;
}

/** The Runs page: every AI skill run, newest first, with its status, emails and results. */
export function RunsPage() {
  const runs = useRuns();
  const actions = useActions();
  return (
    <div className="pb-10">
      <PageHeader
        title="Runs"
        intro="Each time you use an AI skill action, Winnowbox follows it here: in progress, failed or succeeded, and what it did. Open a run to see the results."
      />
      <Gate query={runs} what="the runs" rows={4}>
        {(all) => (all.length === 0 ? <Empty /> : <RunList runs={all} actions={actions.data} />)}
      </Gate>
    </div>
  );
}

function Empty() {
  return (
    <p className="rounded-xl border border-border bg-surface p-6 text-center text-sm text-muted">
      No runs yet. Use an AI skill action, such as Classify, on an email, and it shows up here.
    </p>
  );
}

function RunList({ runs, actions }: { runs: Run[]; actions: Action[] | undefined }) {
  return (
    <ul aria-label="Runs" className="space-y-2">
      {runs.map((run) => (
        <RunItem key={run.id} run={run} actions={actions} />
      ))}
    </ul>
  );
}

async function copyRunId(id: string): Promise<void> {
  try {
    await navigator.clipboard.writeText(id);
  } catch {
    // Clipboard blocked: the ID is selectable text beside the button.
  }
}

function RunItem({ run, actions }: { run: Run; actions: Action[] | undefined }) {
  const [open, setOpen] = useState(false);
  const cancel = useCancelRun();
  const queued = run.status === "queued";
  const simple = simpleStatus(run.status);
  const title = runTitle(run, actions);
  const count = run.thread_ids.length;
  const panelId = `run-${run.id}`;
  const words = outcomeWords(run, actions);
  const took = duration(run);
  const held = useHeldAnswer(run.id);
  const answer = run.answer ?? held?.answer;
  const inbox = useInbox();
  const again = useRunAction();
  const { toast } = useToast();
  // A run whose answer isn't stored has no stored subjects either: take them from the inbox while the email is there.
  const subjects = run.thread_ids.map(
    (id, index) => run.thread_subjects?.[index] ?? held?.subjects.get(id) ?? inbox.data?.threads[id]?.subject ?? null,
  );
  const named = new Map(run.thread_ids.flatMap((id, index) => (subjects[index] ? [[id, subjects[index]] as const] : [])));
  const section = inbox.data?.sections.find((s) => s.thread_ids.includes(run.thread_ids[0] ?? ""));
  const first = subjects.find((s) => s);

  return (
    <li className="rounded-xl border border-border bg-surface" data-testid={`run-${run.id}`} data-status={simple}>
      <button
        type="button"
        aria-expanded={open}
        aria-controls={panelId}
        onClick={() => setOpen(!open)}
        className="flex w-full flex-wrap items-center gap-x-3 gap-y-1 rounded-xl p-3 text-left sm:p-4"
      >
        {open ? <ChevronDown aria-hidden className="size-4 shrink-0 text-muted" /> : <ChevronRight aria-hidden className="size-4 shrink-0 text-muted" />}
        <span className="min-w-0 flex-1 basis-48">
          <span className="block text-sm font-medium text-text">{title}</span>
          <span className="block truncate text-xs text-muted">
            {count === 0 ? "No emails" : first ? `${first}${count > 1 ? ` and ${count - 1} more` : ""}` : `${count} ${count === 1 ? "email" : "emails"}`}
          </span>
        </span>
        <Badge tone={queued ? "neutral" : SIMPLE_TONE[simple]}>
          {isInFlight(run.status) && !queued ? <Spinner className="size-3 text-current" /> : null}
          {queued ? "Queued" : SIMPLE_TEXT[simple]}
        </Badge>
        <span className="text-xs text-muted tabular-nums">{when(run.created_at)}</span>
      </button>
      {open ? (
        <div id={panelId} className="space-y-3 border-t border-border p-3 text-sm sm:p-4">
          <dl className="grid grid-cols-[max-content_1fr] gap-x-4 gap-y-1 text-xs">
            <dt className="text-muted">Started</dt>
            <dd className="text-text">{when(run.created_at)}</dd>
            <dt className="text-muted">Finished</dt>
            <dd className="text-text">{run.finished_at ? `${when(run.finished_at)}${took ? ` (${took})` : ""}` : "Not yet"}</dd>
            <dt className="text-muted">Run ID</dt>
            <dd className="flex flex-wrap items-center gap-2">
              <code data-testid="run-id" className="font-mono text-text select-all">
                {run.id}
              </code>
              <button
                type="button"
                aria-label="Copy run ID"
                onClick={() => void copyRunId(run.id)}
                className="inline-flex items-center gap-1 rounded-md border border-border px-1.5 py-0.5 text-muted hover:text-text"
              >
                <Copy aria-hidden className="size-3" />
                Copy
              </button>
            </dd>
            {run.skill ? (
              <>
                <dt className="text-muted">Skill</dt>
                <dd>
                  <code className="font-mono text-text">{run.skill}</code>
                </dd>
              </>
            ) : null}
            {DETAIL[run.status] ? (
              <>
                <dt className="text-muted">Status</dt>
                <dd className="text-text">{DETAIL[run.status]}</dd>
              </>
            ) : null}
          </dl>

          <section aria-label="Emails">
            <h3 className="mb-1 text-xs font-medium tracking-wide text-muted uppercase">Emails ({count})</h3>
            {count === 0 ? (
              <p className="text-muted">This run did not use an email.</p>
            ) : (
              <ul className="list-disc space-y-0.5 pl-5 text-text">
                {subjects.map((subject, index) => (
                  <li key={run.thread_ids[index]}>{subject ?? <span className="text-muted">An email that has left the inbox</span>}</li>
                ))}
              </ul>
            )}
          </section>

          {run.error ? (
            <section aria-label="Error" className="rounded-xl border border-danger/30 bg-danger/10 p-3">
              <h3 className="mb-1 text-xs font-medium tracking-wide text-danger uppercase">What went wrong</h3>
              <p className="text-text">{run.error.message}</p>
            </section>
          ) : null}

          {run.question ? (
            <section aria-label="Question from Claude" className="rounded-xl border border-warn/30 bg-warn/10 p-3">
              <h3 className="mb-1 text-xs font-medium tracking-wide text-warn uppercase">Claude asks</h3>
              <p className="whitespace-pre-wrap text-text">{run.question}</p>
            </section>
          ) : null}

          {answer ? (
            <section aria-label="Answer">
              <h3 className="mb-1 text-xs font-medium tracking-wide text-muted uppercase">Answer</h3>
              {run.answer_not_kept ? <p className="mb-2 text-xs text-muted">{NOT_KEPT}</p> : null}
              <SkillAnswerView answer={answer} subjects={named} />
            </section>
          ) : null}

          {run.answer_not_kept && !held ? (
            <section aria-label="Answer" className="space-y-2">
              <p className="text-text">The answer isn&apos;t here any more: Winnowbox doesn&apos;t save what an AI writes about your mail.</p>
              <Button
                size="sm"
                loading={again.isPending}
                disabled={!section || !run.action_id}
                onClick={() =>
                  run.action_id &&
                  section &&
                  again.mutate(
                    { action_id: run.action_id, thread_ids: run.thread_ids, section_key: section.key },
                    {
                      // Silent when all went well: the new run shows in the list.
                      onSuccess: (data) => {
                        if (data.stopped !== undefined || data.held_thread_ids?.length) toast(runStartedToast(title, data));
                      },
                    },
                  )
                }
              >
                Run again
              </Button>
            </section>
          ) : null}

          {words && !answer && !run.answer_not_kept ? (
            <section aria-label="Results">
              <h3 className="mb-1 text-xs font-medium tracking-wide text-muted uppercase">Results</h3>
              <p className="text-text">{words.text}</p>
              {words.linkToRules ? (
                <p className="mt-1">
                  <Link to="/classification" className="text-accent hover:underline">
                    Improve your classification rules
                  </Link>
                </p>
              ) : null}
            </section>
          ) : null}

          {run.postings && run.postings.length > 0 ? (
            <section aria-label="Job postings">
              <h3 className="mb-1 text-xs font-medium tracking-wide text-muted uppercase">Postings</h3>
              <ol className="space-y-1">
                {run.postings.map((posting) => (
                  <li key={posting.number} className="flex gap-2">
                    <span className="w-5 shrink-0 text-right text-muted tabular-nums">{posting.number}.</span>
                    <span className="text-text">
                      {posting.title}
                      {posting.company ? <span className="text-muted"> · {posting.company}</span> : null}
                    </span>
                  </li>
                ))}
              </ol>
            </section>
          ) : null}

          {queued ? (
            <Button variant="ghost" size="sm" loading={cancel.isPending} onClick={() => cancel.mutate({ id: run.id })}>
              Cancel this run
            </Button>
          ) : null}

          {!queued && !run.error && !words && !run.question && !(run.postings && run.postings.length > 0) ? (
            <p className="text-muted">{isInFlight(run.status) ? "Still working. This page refreshes by itself." : "This run reported no results."}</p>
          ) : null}

          {run.session_url && /^https?:\/\//i.test(run.session_url) ? (
            <a href={run.session_url} target="_blank" rel="noopener noreferrer" className="inline-flex items-center gap-1.5 text-accent hover:underline">
              Open the Claude session
              <ExternalLink aria-hidden className="size-3.5" />
            </a>
          ) : null}
        </div>
      ) : null}
    </li>
  );
}
