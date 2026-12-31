import { skillOffReason, useStatus } from "@/api/hooks";
import { Archive, ChevronDown, CircleAlert, CheckCheck, Eye, EyeOff, FolderInput, Tag, Trash2, X } from "lucide-react";
import { Popover } from "radix-ui";
import { useMemo, useRef, useState } from "react";
import type { Action, Label, RunsStarted, ThreadResult } from "@/api/models";
import {
  errorMessage,
  notReached,
  resultToast,
  summarizeResults,
  useArchive,
  useConfirmClassification,
  useMoveThreads,
  useRunAction,
  useTrash,
} from "@/api/mutations";
import { iconForAction } from "@/components/ui/action-icons";
import { Button } from "@/components/ui/button";
import { ConfirmDialog } from "@/components/ui/dialog";
import { Menu, MenuContent, MenuItem, MenuTrigger } from "@/components/ui/menu";
import { Spinner } from "@/components/ui/spinner";
import { useToast } from "@/components/ui/toast";
import { HELD_REASON, runStartedToast } from "@/features/inbox/commands";
import { isIgnored, useIgnore } from "@/features/inbox/ignore";
import { LabelPicker, LabelPopoverContent } from "@/features/inbox/LabelPicker";
import { MoveItems } from "@/features/inbox/RowActions";
import type { BulkBarProps } from "@/features/inbox/slots";
import { allInAiSections, bulkActionItems, callsFor, confirmItems } from "./selection-rules";

/** How many calls a click takes, in words. */
function callsSentence(action: Action, { calls, apart }: { calls: number; apart: number }): string {
  if (!action.together || action.per_call_limit === 1) return `This takes ${calls} AI calls, one for each email.`;
  // Only a gallery skill's emails are split by how long they are.
  if (action.skill?.startsWith("winnowbox:")) return `This takes ${calls} AI calls, or more if the emails are long.`;
  const note = apart > 0 ? ` That includes ${apart} for emails that seem to give orders to an AI, which go apart.` : "";
  return `This takes ${calls} AI calls.${note}`;
}

const CLAUDE_OFF = "Claude is not connected";
/** Emails in one call to a chosen AI (`GROUP` in app/api/classify_ai.py). */
const AI_GROUP = 5;
/** More calls than this and the page says how many before starting. */
const FEW_CALLS = 3;
const plural = (n: number, word: string) => `${n} ${word}${n === 1 ? "" : "s"}`;

interface Failure {
  threadId: string;
  error: string;
}

interface Report {
  attempted: number;
  failures: Failure[];
  /** Said instead of "could not be changed", for a skill that got part of the way. */
  done?: number;
}

/**
 * The bar over the checked rows (guide 9.4). Every button is one click and one request, and every
 * control is off while a request runs. After a bulk write, the threads that failed stay checked
 * and are listed with the server's reason; the ones that worked are unchecked.
 */
export function BulkBar({ items, sections, labels, actions, threads, runnerReady, onClear, onRetain }: BulkBarProps) {
  const { toast } = useToast();
  const move = useMoveThreads();
  const confirm = useConfirmClassification();
  const archive = useArchive();
  const trash = useTrash();
  const status = useStatus().data;
  const standIn = status?.runner.state === "demo";
  const classify = status?.classify;
  // On a chosen AI, Classify sends a few emails a call, not as many as Claude takes in one run.
  const asRun = (action: Action) =>
    action.handler === "classify" && classify?.by === "ai" ? { ...action, per_call_limit: AI_GROUP } : action;
  const runAction = useRunAction();
  const { ignore, stopIgnoring } = useIgnore(labels);

  const guard = useRef(false);
  const [working, setWorking] = useState(false);
  const [report, setReport] = useState<Report | null>(null);
  const [problem, setProblem] = useState<string | null>(null);
  const [askDelete, setAskDelete] = useState(false);
  const [askRun, setAskRun] = useState<Action | null>(null);
  const [labelsOpen, setLabelsOpen] = useState(false);

  const sectionByKey = useMemo(() => new Map(sections.map((section) => [section.key, section])), [sections]);
  const ids = useMemo(() => [...new Set(items.map((item) => item.threadId))], [items]);
  const count = ids.length;
  const showConfirm = allInAiSections(items, sectionByKey);
  const ignoredIds = ids.filter((id) => isIgnored(threads[id]?.label_ids ?? [], labels));
  const toIgnore = ids.filter((id) => !ignoredIds.includes(id));
  const skillActions = useMemo(() => bulkActionItems(items, sectionByKey, actions), [items, sectionByKey, actions]);

  const subjectOf = (id: string) => threads[id]?.subject.trim() || "(no subject)";

  /** Run one bulk write. The guard makes a second click in the same moment do nothing. */
  const perform = async (
    write: () => Promise<{ results: ThreadResult[] }>,
    verb: string,
    okTitle?: (emails: number) => string,
  ): Promise<boolean> => {
    if (guard.current) return false;
    guard.current = true;
    setWorking(true);
    setReport(null);
    setProblem(null);
    try {
      const { results } = await write();
      const failed = results.filter((result) => result.status === "failed");
      toast(okTitle && failed.length === 0 ? { title: okTitle(results.length), tone: "ok" } : resultToast(results, verb));
      if (failed.length === 0) {
        onClear();
        return true;
      }
      onRetain(summarizeResults(results).failedIds);
      setReport({ attempted: results.length, failures: failed.map((result) => ({ threadId: result.thread_id, error: result.error ?? "Failed" })) });
      return false;
    } catch (error) {
      // The mutation already showed a toast. Keep the selection so the owner can try again.
      setProblem(errorMessage(error));
      return false;
    } finally {
      guard.current = false;
      setWorking(false);
    }
  };

  const doMove = (label: Label | null) =>
    perform(
      () => move.mutateAsync({ thread_ids: ids, label_id: label?.id ?? null }),
      "Moved",
      (n) => (label ? `Moved ${plural(n, "email")} to ${label.name}` : `Moved ${plural(n, "email")} to Uncategorized`),
    );
  const doConfirm = () => perform(() => confirm.mutateAsync({ items: confirmItems(items, sectionByKey) }), "Confirmed");
  const doArchive = () => perform(() => archive.mutateAsync({ thread_ids: ids }), "Archived");
  const doIgnore = () =>
    perform(() => ignore(toIgnore), "Ignored", (n) => `Ignored ${plural(n, "email")}`);
  const doStopIgnoring = () =>
    perform(() => stopIgnoring(ignoredIds), "Stopped ignoring", (n) => `Stopped ignoring ${plural(n, "email")}`);
  const doTrash = () => perform(() => trash.mutateAsync({ thread_ids: ids }), "Moved to trash");

  const doRun = async (actionId: string, label: string) => {
    if (guard.current) return;
    guard.current = true;
    setWorking(true);
    setReport(null);
    setProblem(null);
    try {
      const sectionKey = items[0]?.sectionKey ?? "";
      // Some skills go in several requests: each names a section of its own first email.
      const sections = Object.fromEntries(items.map((item) => [item.threadId, item.sectionKey]));
      const data = await runAction.mutateAsync({ action_id: actionId, thread_ids: ids, section_key: sectionKey, sections });
      toast(runStartedToast(label, data, standIn, (id) => threads[id]?.subject));
      const left = unreached(data);
      if (left.length === 0) return onClear();
      // Only what wasn't reached stays ticked, so running again doesn't pay for the rest twice.
      onRetain(left);
      setReport({ attempted: ids.length, done: ids.length - left.length, failures: left.map((id) => ({ threadId: id, error: whyNot(data, id) })) });
    } catch (error) {
      setProblem(errorMessage(error));
    } finally {
      guard.current = false;
      setWorking(false);
    }
  };

  /** The ticked emails to keep ticked: none when everything went as asked. */
  const unreached = (data: RunsStarted) => {
    const wrong =
      data.stopped !== undefined ||
      data.remaining > 0 ||
      (data.held_thread_ids?.length ?? 0) > 0 ||
      (data.left_out?.length ?? 0) > 0 ||
      data.runs.some((run) => run.status === "failed");
    return wrong ? notReached(ids, data) : [];
  };
  const whyNot = (data: RunsStarted, id: string) => {
    if (data.held_thread_ids?.includes(id)) return HELD_REASON;
    if (data.left_out?.includes(id)) return "Seems to give orders to an AI, so it was left out. Run it by itself.";
    return data.stopped ?? data.runs.find((run) => run.status === "failed")?.error?.message ?? "Not reached.";
  };

  const stillChecked = new Set(ids);
  const shownFailures = report?.failures.filter((failure) => stillChecked.has(failure.threadId)) ?? [];

  return (
    <div
      role="region"
      aria-label="Bulk actions"
      aria-busy={working || undefined}
      className="animate-rise rounded-2xl border border-border-strong bg-surface-2/95 p-2 shadow-pop backdrop-blur"
    >
      {shownFailures.length > 0 && report ? (
        <div role="alert" className="mb-2 rounded-xl border border-danger/30 bg-danger/10 px-3 py-2 text-sm">
          <p className="flex items-center gap-2 font-medium text-text">
            <CircleAlert aria-hidden className="size-4 shrink-0 text-danger" />
            {report.done === undefined
              ? `${shownFailures.length} of ${report.attempted} could not be changed. They stay checked.`
              : `${report.done} done, ${shownFailures.length} not reached. ${shownFailures.length === 1 ? "It stays" : "They stay"} checked.`}
          </p>
          <ul className="mt-1.5 max-h-32 list-none space-y-0.5 overflow-y-auto p-0 text-xs text-muted">
            {shownFailures.map((failure) => (
              <li key={failure.threadId} className="break-words">
                <span className="text-text">{subjectOf(failure.threadId)}</span>: {failure.error}
              </li>
            ))}
          </ul>
        </div>
      ) : null}
      {problem ? (
        <p role="alert" className="mb-2 flex items-center gap-2 rounded-xl border border-danger/30 bg-danger/10 px-3 py-2 text-sm text-text">
          <CircleAlert aria-hidden className="size-4 shrink-0 text-danger" />
          {problem} Your selection is kept.
        </p>
      ) : null}

      <div className="flex flex-wrap items-center gap-1.5">
        <p aria-live="polite" className="flex items-center gap-2 px-2 text-sm font-medium text-text tabular-nums">
          {`${count} selected`}
          {working ? (
            <>
              <Spinner />
              <span className="sr-only">Working</span>
            </>
          ) : null}
        </p>

        {showConfirm ? (
          <Button size="sm" variant="primary" disabled={working} onClick={() => void doConfirm()}>
            <CheckCheck aria-hidden className="size-3.5" />
            Confirm classification
          </Button>
        ) : null}

        <Menu>
          <MenuTrigger asChild>
            <Button size="sm" disabled={working}>
              <FolderInput aria-hidden className="size-3.5" />
              Move to group
              <ChevronDown aria-hidden className="size-3.5" />
            </Button>
          </MenuTrigger>
          <MenuContent className="max-h-72 overflow-y-auto">
            <MoveItems labels={labels} currentIds={new Set()} marked={false} onMove={(label) => void doMove(label)} />
          </MenuContent>
        </Menu>

        <Popover.Root open={labelsOpen} onOpenChange={setLabelsOpen}>
          <Popover.Trigger asChild>
            <Button size="sm" disabled={working}>
              <Tag aria-hidden className="size-3.5" />
              Label
              <ChevronDown aria-hidden className="size-3.5" />
            </Button>
          </Popover.Trigger>
          <LabelPopoverContent label="Label menu">
            <LabelPicker labels={labels} threadIds={ids} threads={threads} title={`Labels for ${plural(count, "email")}`} />
          </LabelPopoverContent>
        </Popover.Root>

        <Button size="sm" disabled={working} onClick={() => void doArchive()}>
          <Archive aria-hidden className="size-3.5" />
          Archive
        </Button>

        {toIgnore.length > 0 ? (
          <Button size="sm" disabled={working} onClick={() => void doIgnore()}>
            <EyeOff aria-hidden className="size-3.5" />
            Ignore
          </Button>
        ) : null}
        {ignoredIds.length > 0 ? (
          <Button size="sm" disabled={working} onClick={() => void doStopIgnoring()}>
            <Eye aria-hidden className="size-3.5" />
            Stop ignoring
          </Button>
        ) : null}

        {skillActions.length > 0 ? (
          <Menu>
            <MenuTrigger asChild>
              <Button size="sm" disabled={working}>
                Actions
                <ChevronDown aria-hidden className="size-3.5" />
              </Button>
            </MenuTrigger>
            <MenuContent className="max-h-72 overflow-y-auto">
              {skillActions.map(({ action, blockedReason }) => {
                const reason = blockedReason ?? skillOffReason(action, runnerReady, classify, CLAUDE_OFF);
                return (
                  <MenuItem
                    key={action.id}
                    icon={iconForAction(action)}
                    disabled={Boolean(reason)}
                    hint={reason}
                    onSelect={() => (callsFor(asRun(action), ids, threads).calls > FEW_CALLS ? setAskRun(action) : void doRun(action.id, action.label))}
                  >
                    {action.label}
                  </MenuItem>
                );
              })}
            </MenuContent>
          </Menu>
        ) : null}

        <Button size="sm" variant="danger" disabled={working} onClick={() => setAskDelete(true)}>
          <Trash2 aria-hidden className="size-3.5" />
          Delete
        </Button>
        <Button size="sm" variant="ghost" disabled={working} className="ml-auto" onClick={onClear}>
          <X aria-hidden className="size-3.5" />
          Clear
        </Button>
      </div>

      <ConfirmDialog
        open={askRun !== null}
        onOpenChange={(open) => !open && setAskRun(null)}
        title={`Run ${askRun?.label ?? ""} on ${plural(count, "email")}?`}
        description={askRun ? callsSentence(asRun(askRun), callsFor(asRun(askRun), ids, threads)) : ""}
        confirmLabel="Run"
        tone="primary"
        onConfirm={() => {
          if (askRun) void doRun(askRun.id, askRun.label);
        }}
      />

      <ConfirmDialog
        open={askDelete}
        onOpenChange={setAskDelete}
        title={`Delete ${plural(count, "email")}?`}
        description="They move to Gmail's trash, where they stay for 30 days."
        confirmLabel="Delete"
        onConfirm={() => void doTrash()}
      />
    </div>
  );
}
