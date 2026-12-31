import { useCallback, useRef } from "react";
import type { Action, RunsStarted, Section, ThreadSummary } from "@/api/models";
import { useStatus } from "@/api/hooks";
import { resultToast, useArchive, useConfirmClassification, useMoveThreads, useRunAction, useTrash } from "@/api/mutations";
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
export function runStartedToast(label: string, data: RunsStarted, standIn = false): ToastOptions {
  const archived = data.archived.filter((item) => item.status === "ok").length;
  const archivedText = archived > 0 ? `Archived ${archived} marked done.` : undefined;
  const leftText =
    data.remaining > 0 ? `${data.remaining} ${data.remaining === 1 ? "email was" : "emails were"} not reached. Try again.` : undefined;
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
    return { title: `${label} finished`, description: [NOT_KEPT, leftText].filter(Boolean).join(" "), tone: "ok" };
  }
  return {
    title: `${label} started`,
    description: [
      standIn && data.runs.every((run) => run.skill?.startsWith("winnowbox:"))
        ? EXAMPLE_NOTE
        : `Claude is working on ${emails} ${emails === 1 ? "email" : "emails"}.`,
      archivedText, leftText,
    ].filter(Boolean).join(" "),
    tone: "info",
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
        .then((data) => toast(runStartedToast(action.label, data, standIn)), () => undefined),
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
