import { useQueryClient } from "@tanstack/react-query";
import { ListOrdered } from "lucide-react";
import { useEffect, useId, useMemo, useRef, useState, type FormEvent } from "react";
import { useInbox, usePipelineSteps, useRun, useThreadDetail } from "@/api/hooks";
import { queryKeys } from "@/api/keys";
import type { JobArgs, Posting } from "@/api/models";
import { errorMessage, useRunAction } from "@/api/mutations";
import { Banner } from "@/components/ui/banner";
import { Button } from "@/components/ui/button";
import { Checkbox } from "@/components/ui/checkbox";
import { Input } from "@/components/ui/input";
import { Sheet } from "@/components/ui/sheet";
import { Spinner } from "@/components/ui/spinner";
import { useToast } from "@/components/ui/toast";
import { runStartedToast } from "@/features/inbox/commands";
import { isInFlight, runStatusText } from "@/features/inbox/runs";
import type { JobPanelProps } from "@/features/inbox/slots";
import { isWebUrl } from "@/features/thread/linkify";
import { cleanJobs, describeJobRequest, MAX_JOBS, parseThreshold, validateJobRequest, type WhatToRun } from "./rules";

const CLAUDE_OFF = "Claude is not connected, so nothing can run right now.";
const FULL = "full";
const FIT = "fit_analysis";

/** A posting's address: a link when it is http or https, plain text otherwise. The full address stays visible. */
function PostingUrl({ url }: { url: string }) {
  if (!isWebUrl(url)) return <span className="text-xs break-all text-muted">{url}</span>;
  return (
    <a href={url} target="_blank" rel="noopener noreferrer" className="text-xs break-all text-info underline decoration-info/40 underline-offset-2">
      {url}
    </a>
  );
}

/**
 * The Apply to jobs side panel (guide 10.7): what to run, which jobs, a minimum fit, a sentence
 * saying what will happen, then Start. One email at a time. It closes once the run has started.
 */
export function JobPanel({ thread, sectionKey, action, listPostingsAction, runnerReady, onClose }: JobPanelProps) {
  const client = useQueryClient();
  const { toast } = useToast();
  const runAction = useRunAction();
  const steps = usePipelineSteps();
  const detail = useThreadDetail(thread.id);
  const inbox = useInbox();
  const guard = useRef(false);

  const [choice, setChoice] = useState<string>(FULL);
  const [picked, setPicked] = useState<ReadonlySet<number>>(new Set());
  const [typed, setTyped] = useState("");
  const [thresholdText, setThresholdText] = useState("");
  const [listRunId, setListRunId] = useState<string | null>(null);
  const [serverProblem, setServerProblem] = useState<string | null>(null);
  const [starting, setStarting] = useState(false);
  const [listing, setListing] = useState(false);
  const ids = { choice: useId(), jobs: useId(), jobsHelp: useId(), threshold: useId(), thresholdHelp: useId(), summary: useId(), reason: useId() };

  const subject = thread.subject.trim() || "(no subject)";
  const orderedSteps = useMemo(() => [...(steps.data ?? [])].sort((a, b) => a.position - b.position), [steps.data]);

  // A run of this action on this email, as the inbox knows it: waiting for the owner, or still working.
  const mine = (inbox.data?.active_runs ?? []).filter((run) => run.action_id === action.id && run.thread_ids.includes(thread.id));
  const waiting = mine.find((run) => run.status === "needs_input");
  const working = mine.find((run) => run.status !== "needs_input");
  const waitingRun = useRun(waiting?.id ?? null);
  const listRun = useRun(listRunId);
  const listStatus = listRun.data?.status;

  // When the postings list is ready, load the thread again: the list is read from the reply in it.
  useEffect(() => {
    if (listStatus === "completed") void client.invalidateQueries({ queryKey: queryKeys.thread(thread.id) });
  }, [listStatus, client, thread.id]);

  const known = detail.data?.known_postings ?? null;
  const postings: readonly Posting[] | null = (waiting ? waitingRun.data?.postings : null) ?? known ?? listRun.data?.postings ?? null;
  const knownCount = known === null ? null : known.length;

  const jobs = useMemo(() => {
    const checked = (postings ?? []).filter((posting) => picked.has(posting.number)).map((posting) => String(posting.number));
    return cleanJobs([...checked, ...cleanJobs(typed)]);
  }, [postings, picked, typed]);
  const threshold = parseThreshold(thresholdText);

  const what: WhatToRun = useMemo(() => {
    if (choice === FULL) return { kind: "full" };
    if (choice === FIT) return { kind: "fit_analysis" };
    const step = orderedSteps.find((candidate) => candidate.key === choice);
    return step ? { kind: "step", key: step.key, label: step.label } : { kind: "full" };
  }, [choice, orderedSteps]);

  const decision = validateJobRequest(jobs, threshold.value, knownCount);
  const loadingRules = detail.isPending;
  const reason = !runnerReady
    ? CLAUDE_OFF
    : working
      ? "Claude is already working on this email. Wait for it to finish."
      : threshold.problem
        ? threshold.problem
        : !decision.allowed
          ? `${decision.message}.`
          : loadingRules
            ? "Loading this email’s job list…"
            : null;
  const summary = describeJobRequest(what, jobs, threshold.value, knownCount);
  const stopAndAsk = decision.allowed && decision.stopAndAsk && jobs.length === 0;

  const togglePosting = (number: number) =>
    setPicked((previous) => {
      const next = new Set(previous);
      if (next.has(number)) next.delete(number);
      else next.add(number);
      return next;
    });

  const listFirst = async () => {
    if (!listPostingsAction || guard.current) return;
    guard.current = true;
    setListing(true);
    try {
      const data = await runAction.mutateAsync({ action_id: listPostingsAction.id, thread_ids: [thread.id], section_key: sectionKey });
      setListRunId(data.runs[0]?.id ?? null);
    } catch {
      // The mutation showed the error.
    } finally {
      guard.current = false;
      setListing(false);
    }
  };

  const start = async (event: FormEvent) => {
    event.preventDefault();
    if (guard.current || reason) return;
    guard.current = true;
    setStarting(true);
    setServerProblem(null);
    const args: JobArgs = {
      mode: what.kind === "full" ? "full" : "step",
      ...(what.kind === "fit_analysis" ? { step: FIT } : what.kind === "step" ? { step: what.key } : {}),
      ...(jobs.length > 0 ? { jobs } : {}),
      ...(threshold.value !== null ? { threshold: threshold.value } : {}),
    };
    try {
      const data = await runAction.mutateAsync({ action_id: action.id, thread_ids: [thread.id], section_key: sectionKey, args });
      toast(runStartedToast(action.label, data));
      onClose();
    } catch (error) {
      setServerProblem(errorMessage(error));
    } finally {
      guard.current = false;
      setStarting(false);
    }
  };

  const busy = starting || listing;
  const listInFlight = listStatus !== undefined && isInFlight(listStatus);
  const tooMany = jobs.length > MAX_JOBS;

  return (
    <Sheet open onOpenChange={(open) => !open && onClose()} title="Apply to jobs" description={subject}>
      <form onSubmit={(event) => void start(event)} noValidate className="flex flex-col gap-6">
        {waiting ? (
          <section aria-label="Claude needs your choice" className="rounded-xl border border-warn/30 bg-warn/10 px-3 py-2.5 text-sm">
            <p className="font-medium text-text">Claude needs your choice</p>
            {waitingRun.data?.question ? <p className="mt-1 break-words whitespace-pre-wrap text-text/90">{waitingRun.data.question}</p> : null}
            {waitingRun.isPending ? <p className="mt-1 text-muted">Loading the question&hellip;</p> : null}
            {waitingRun.data?.postings && waitingRun.data.postings.length > 0 ? (
              <ol className="mt-2 list-none space-y-1.5 p-0">
                {waitingRun.data.postings.map((posting) => (
                  <li key={posting.number} className="text-xs">
                    <span className="text-text">
                      {posting.number}. {posting.title}
                      {posting.company ? ` · ${posting.company}` : ""}
                    </span>
                    <br />
                    <PostingUrl url={posting.url} />
                  </li>
                ))}
              </ol>
            ) : null}
            <p className="mt-2 text-xs text-muted">Choose below and press Start. That starts a new run and replaces this one.</p>
          </section>
        ) : null}

        <fieldset className="m-0 min-w-0 border-0 p-0">
          <legend className="mb-2 text-sm font-medium text-text">What to run</legend>
          <div className="flex flex-col gap-1">
            <RadioRow id={`${ids.choice}-full`} name={ids.choice} value={FULL} checked={choice === FULL} onSelect={setChoice} label="Full pipeline" />
            <RadioRow id={`${ids.choice}-fit`} name={ids.choice} value={FIT} checked={choice === FIT} onSelect={setChoice} label="Fit analysis only" />
            {orderedSteps.map((step) => (
              <RadioRow
                key={step.key}
                id={`${ids.choice}-${step.key}`}
                name={ids.choice}
                value={step.key}
                checked={choice === step.key}
                onSelect={setChoice}
                label={`${step.position}. ${step.label}`}
              />
            ))}
          </div>
          {steps.isError ? <p className="mt-1 text-xs text-muted">The list of steps could not be loaded. You can still run the full pipeline or the fit analysis.</p> : null}
          {steps.isPending ? <p className="mt-1 text-xs text-muted">Loading steps&hellip;</p> : null}
        </fieldset>

        <fieldset className="m-0 min-w-0 border-0 p-0">
          <legend className="mb-2 text-sm font-medium text-text">Jobs</legend>
          {postings && postings.length > 0 ? (
            <ul aria-label="Job postings found in this email" className="m-0 mb-3 list-none space-y-1.5 p-0">
              {postings.map((posting) => {
                const id = `${ids.jobs}-posting-${posting.number}`;
                return (
                  <li key={posting.number} className="flex items-start gap-2.5 rounded-lg border border-border bg-surface-2/50 px-2.5 py-2">
                    <Checkbox id={id} checked={picked.has(posting.number)} onChange={() => togglePosting(posting.number)} className="mt-0.5" />
                    <div className="min-w-0 flex-1">
                      <label htmlFor={id} className="block cursor-pointer text-sm break-words text-text">
                        {posting.number}. {posting.title}
                        {posting.company ? <span className="text-muted">{` · ${posting.company}`}</span> : null}
                      </label>
                      <PostingUrl url={posting.url} />
                    </div>
                  </li>
                );
              })}
            </ul>
          ) : (
            <p className="mb-2 text-xs text-muted">
              {detail.isPending ? "Looking for a job list in this email…" : "No job list for this email yet. Leave Jobs empty, or list the postings first."}
            </p>
          )}

          {listPostingsAction ? (
            <div className="mb-3">
              <Button
                size="sm"
                variant="secondary"
                loading={listing}
                disabled={!runnerReady || busy || listInFlight}
                onClick={() => void listFirst()}
              >
                <ListOrdered aria-hidden className="size-3.5" />
                {listPostingsAction.label} first
              </Button>
              {listRunId && listStatus ? (
                <p role="status" className="mt-1.5 flex items-center gap-1.5 text-xs text-muted">
                  {listInFlight ? <Spinner className="size-3" /> : null}
                  {listStatus === "completed"
                    ? "The list is ready. Tick the jobs you want."
                    : listStatus === "failed" || listStatus === "unknown" || listStatus === "cancelled"
                      ? `Listing ${runStatusText(listStatus).toLowerCase()}${listRun.data?.error ? `: ${listRun.data.error.message}` : "."}`
                      : `Listing the postings: ${runStatusText(listStatus).toLowerCase()}…`}
                </p>
              ) : null}
            </div>
          ) : null}

          <label htmlFor={ids.jobs} className="mb-1 block text-xs font-medium text-muted">
            Or type names or numbers, separated by commas
          </label>
          <Input
            id={ids.jobs}
            value={typed}
            autoComplete="off"
            placeholder="2, 3 or Acme engineer"
            aria-invalid={tooMany || undefined}
            aria-describedby={ids.jobsHelp}
            onChange={(event) => setTyped(event.target.value)}
          />
          <p id={ids.jobsHelp} className="mt-1 text-xs text-muted">
            Numbers refer to the list above. At most {MAX_JOBS} jobs.{jobs.length > 0 ? ` ${jobs.length} chosen.` : ""}
          </p>
        </fieldset>

        <div>
          <label htmlFor={ids.threshold} className="mb-2 block text-sm font-medium text-text">
            Minimum fit <span className="font-normal text-muted">(1 to 10, optional)</span>
          </label>
          <Input
            id={ids.threshold}
            value={thresholdText}
            inputMode="numeric"
            autoComplete="off"
            className="w-24"
            aria-invalid={threshold.problem ? true : undefined}
            aria-describedby={ids.thresholdHelp}
            onChange={(event) => setThresholdText(event.target.value)}
          />
          <p id={ids.thresholdHelp} role={threshold.problem ? "alert" : undefined} className={threshold.problem ? "mt-1 text-xs text-danger" : "mt-1 text-xs text-muted"}>
            {threshold.problem ?? "Only jobs that fit at least this well are applied to."}
          </p>
        </div>

        <div className="rounded-xl border border-border bg-surface-2/60 px-3 py-2.5">
          <p id={ids.summary} aria-live="polite" className="text-sm text-text">
            {summary}
          </p>
          {stopAndAsk ? <p className="mt-1 text-xs text-muted">No jobs or minimum fit are set, so Claude may come back to ask.</p> : null}
        </div>

        {serverProblem ? (
          <Banner tone="danger">{serverProblem}</Banner>
        ) : null}

        <div className="flex flex-wrap items-center justify-end gap-3">
          {reason ? (
            <p id={ids.reason} className="min-w-0 flex-1 text-xs text-muted">
              {reason}
            </p>
          ) : null}
          <Button type="submit" variant="primary" loading={starting} disabled={Boolean(reason) || busy} aria-describedby={`${ids.summary}${reason ? ` ${ids.reason}` : ""}`}>
            Start
          </Button>
        </div>
      </form>
    </Sheet>
  );
}

interface RadioRowProps {
  id: string;
  name: string;
  value: string;
  checked: boolean;
  label: string;
  onSelect: (value: string) => void;
}

function RadioRow({ id, name, value, checked, label, onSelect }: RadioRowProps) {
  return (
    <label htmlFor={id} className="flex cursor-pointer items-start gap-2.5 rounded-lg px-2 py-1.5 text-sm text-text hover:bg-surface-2">
      <input id={id} type="radio" name={name} value={value} checked={checked} onChange={() => onSelect(value)} className="mt-0.5 size-4 shrink-0 accent-accent" />
      <span className="min-w-0 break-words">{label}</span>
    </label>
  );
}
