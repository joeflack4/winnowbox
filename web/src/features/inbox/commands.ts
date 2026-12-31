import { useCallback, useRef } from "react";
import type { Action, RunsStarted, Section, ThreadSummary } from "@/api/models";
import { useStatus } from "@/api/hooks";
import { isBadAnswer, resultToast, useArchive, useConfirmClassification, useMoveThreads, useRunAction, useTrash } from "@/api/mutations";
import { useToast, type ToastOptions } from "@/components/ui/toast";
import { EXAMPLE_NOTE, NOT_KEPT } from "@/features/skills/SkillAnswerView";
import type { ThreadFocus } from "./slots";

/** The row an action was clicked on. */
export interface RowContext {
  thread: ThreadSummary;
  section: Section;
}

export interface CommandHandlers {
  /** Open the thread under its row, optionally focusing the reply box. */
  openThread: (context: RowContext, focus: ThreadFocus | null) => void;
  /** Open the Apply to jobs side panel. */
  openJobPanel: (context: RowContext, action: Action) => void;
  /** Ask "Delete this email?"; the page calls `deleteThread` on yes. The row's Delete (ellipsis menu) calls it. */
  askDelete: (context: RowContext) => void;
}

/** The toast after a run was started (or nothing needed to run). */
/** "A, B and 3 more": which emails, by subject where the page has it. */
function named(ids: readonly string[], subjectOf?: (id: string) => string | undefined): string {
  const names = ids.flatMap((id) => subjectOf?.(id) || []).slice(0, 3);
  if (names.length === 0) return "";
  const more = ids.length - names.length;
  return ` (${names.join(", ")}${more > 0 ? ` and ${more} more` : ""})`;
}

/** Why emails held back were not started. */
export const HELD_REASON = "Seems to give orders to an AI, and only 5 runs of such email go at a time. Run it when those finish.";

export function runStartedToast(
  label: string,
  data: RunsStarted,
  standIn = false,
  subjectOf?: (id: string) => string | undefined,
): ToastOptions {
  const archived = data.archived.filter((item) => item.status === "ok").length;
  const archivedText = archived > 0 ? `Archived ${archived} marked done.` : undefined;
  const leftText =
    data.remaining > 0 ? `${data.remaining} ${data.remaining === 1 ? "email was" : "emails were"} not reached. Try again.` : undefined;
  const held = data.held_thread_ids ?? [];
  const heldText =
    held.length > 0
      ? `${held.length} not started${named(held, subjectOf)}: ${held.length === 1 ? "it seems" : "they seem"} to give orders to an AI, and only 5 runs of such email go ${data.ai && data.ai !== "default" ? "in ten minutes" : "at a time"}.`
      : undefined;
  // Before the check below: on their own AI an email it refused is not a click that stopped.
  const onTheirs = data.ai !== undefined && data.ai !== null && data.ai !== "default" && data.runs.every((run) => run.skill?.startsWith("classify"));
  if (onTheirs && (data.runs.length > 0 || data.stopped !== undefined)) {
    return theirClassifyToast(label, data, subjectOf, [archivedText, heldText, leftText]);
  }
  const leftOut = new Set(data.left_out ?? []);
  const done = new Set(data.runs.filter((run) => run.status !== "failed").flatMap((run) => run.thread_ids).filter((id) => !leftOut.has(id))).size;
  const unreached = data.remaining + new Set(data.runs.filter((run) => run.status === "failed").flatMap((run) => run.thread_ids)).size;
  const broke = data.stopped ?? data.runs.find((run) => run.status === "failed")?.error?.message;
  // Part of a click that took several requests: say how far it got.
  if (data.stopped !== undefined || (broke !== undefined && done > 0)) {
    return { title: `${label} stopped`, description: `${done} done, ${unreached} not reached. ${broke ?? ""}`.trim(), tone: "danger" };
  }
  if (data.runs.length === 0 && heldText) return { title: `${label} not started`, description: heldText, tone: "danger" };
  if (data.runs.length === 0) {
    return {
      title: archived > 0 ? "Nothing left to classify" : "Nothing to do",
      description: [archivedText, leftText].filter(Boolean).join(" ") || undefined,
      tone: "info",
    };
  }
  const emails = new Set(data.runs.flatMap((run) => run.thread_ids)).size;
  const failed = data.runs.find((run) => run.status === "failed");
  if (failed) return { title: `${label} failed`, description: [failed.error?.message, leftText].filter(Boolean).join(" "), tone: "danger" };
  if (data.runs.every((run) => run.answer_not_kept)) {
    return { title: `${label} finished`, description: [NOT_KEPT, heldText, leftText].filter(Boolean).join(" "), tone: "ok" };
  }
  return {
    title: `${label} started`,
    description: [
      standIn && data.runs.every((run) => run.skill?.startsWith("winnowbox:"))
        ? EXAMPLE_NOTE
        : `Claude is working on ${emails} ${emails === 1 ? "email" : "emails"}.`,
      archivedText, heldText, leftText,
    ].filter(Boolean).join(" "),
    tone: "info",
  };
}

/** Classify on the person's own AI: what it did, also when it ended early, and which emails it couldn't sort. */
function theirClassifyToast(
  label: string,
  data: RunsStarted,
  subjectOf: ((id: string) => string | undefined) | undefined,
  [archivedText, heldText, leftText]: readonly (string | undefined)[],
): ToastOptions {
  const suggested = data.runs.reduce((sum, run) => sum + (run.outcome?.applied ?? 0), 0);
  const unsorted = data.unsorted_thread_ids ?? [];
  // Refused or unreadable by itself. Those that only shared such a call are asked again, or are among the not reached.
  const unread = [...new Set(data.runs.filter((run) => isBadAnswer(run) && run.thread_ids.length === 1).flatMap((run) => run.thread_ids))];
  // Nothing but refusals is more likely the model than the mail. The hosted AI's model isn't the person's to set.
  const wrongModel =
    data.ai?.startsWith("own:") && data.runs.length > 0 && data.runs.every((run) => run.error?.code === "ai_refused");
  const broke = data.stopped ?? data.runs.find((run) => run.status === "failed" && !isBadAnswer(run))?.error?.message;
  return {
    title: `${label} ${broke === undefined && !wrongModel ? "finished" : "stopped"}`,
    description: [
      `${suggested} ${suggested === 1 ? "suggestion" : "suggestions"} to confirm.`,
      unsorted.length > 0
        ? `${unsorted.length} left Uncategorized${named(unsorted, subjectOf)}: the AI gave no label.`
        : undefined,
      unread.length > 0
        ? `${unread.length} not sorted${named(unread, subjectOf)}: the AI refused, or its answer couldn't be read.`
        : undefined,
      broke,
      wrongModel ? "The AI refused every request: the model may be wrong. Check it in Settings, under Your AI." : undefined,
      archivedText,
      heldText,
      leftText,
    ]
      .filter(Boolean)
      .join(" "),
    tone: broke !== undefined && data.stopped !== "You stopped it." ? "danger" : unsorted.length + unread.length > 0 ? "info" : "ok",
  };
}

/** Copy text to the clipboard. Call it directly inside the click handler (browsers insist). */
function copyToClipboard(text: string): Promise<void> {
  if (!navigator.clipboard?.writeText) return Promise.reject(new Error("Clipboard unavailable"));
  return navigator.clipboard.writeText(text);
}

/**
 * What each row button does (guide 10). One set of mutations serves every row. Confirm and
 * Archive call the server directly; Delete asks first; Classify, List postings, Organize (run
 * stage) and owner-made skill actions start a run; Apply to jobs opens the job panel; Reply and
 * Forward open the thread; Organize in its copy stage copies the hierarchy.
 */
export function useInboxCommands(handlers: CommandHandlers) {
  const { toast } = useToast();
  const archive = useArchive();
  const trash = useTrash();
  const confirm = useConfirmClassification();
  const move = useMoveThreads();
  const runAction = useRunAction();
  const standIn = useStatus().data?.runner.state === "demo";
  const focusNonce = useRef(0);

  const startRun = useCallback(
    (action: Action, { thread, section }: RowContext) =>
      runAction
        .mutateAsync({ action_id: action.id, thread_ids: [thread.id], section_key: section.key })
        .then((data) => toast(runStartedToast(action.label, data, standIn, () => thread.subject)), () => undefined),
    [runAction, standIn, toast],
  );

  /** Do the action for one row. Runs synchronously up to the first request, so it may call the clipboard. */
  const invoke = useCallback(
    (action: Action, context: RowContext): void => {
      const { thread, section } = context;
      switch (action.handler) {
        case "confirm_classification": {
          if (!section.label_id) return;
          void confirm
            .mutateAsync({ items: [{ thread_id: thread.id, ai_label_id: section.label_id }] })
            .then((data) => toast(resultToast(data.results, "Confirmed")), () => undefined);
          return;
        }
        case "apply_to_jobs":
          handlers.openJobPanel(context, action);
          return;
        case "reply":
        case "forward": {
          focusNonce.current += 1;
          handlers.openThread(context, { target: action.handler, nonce: focusNonce.current });
          return;
        }
        case "organize_hierarchy": {
          if (thread.organize_stage === "copy" && thread.organize_text) {
            copyToClipboard(thread.organize_text).then(
              () => toast({ title: "Copied to clipboard", tone: "ok" }),
              () => toast({ title: "Couldn't copy", description: "The browser blocked clipboard access.", tone: "danger" }),
            );
            return;
          }
          void startRun(action, context);
          return;
        }
        case "classify_all":
          return;
        default:
          if (action.kind === "skill") void startRun(action, context);
      }
    },
    [confirm, handlers, startRun, toast],
  );

  /** The fixed Archive button of a row: acts at once. */
  const archiveRow = useCallback(
    (thread: ThreadSummary) =>
      archive.mutateAsync({ thread_ids: [thread.id] }).then(
        (data) => toast(resultToast(data.results, "Archived")),
        () => undefined,
      ),
    [archive, toast],
  );

  /** Move to group from a row: `labelId` null is Uncategorized. */
  const moveRow = useCallback(
    (thread: ThreadSummary, labelId: string | null, name: string) =>
      move.mutateAsync({ thread_ids: [thread.id], label_id: labelId }).then(
        (data) => toast(resultToast(data.results, "Moved", labelId ? `Moved to ${name}` : "Moved to Uncategorized")),
        () => undefined,
      ),
    [move, toast],
  );

  /** Called by the page after the owner said yes to the delete dialog. */
  const deleteThread = useCallback(
    (thread: ThreadSummary) =>
      trash.mutateAsync({ thread_ids: [thread.id] }).then(
        (data) => toast(resultToast(data.results, "Moved to trash")),
        () => undefined,
      ),
    [toast, trash],
  );

  return { invoke, deleteThread, archiveRow, moveRow };
}
