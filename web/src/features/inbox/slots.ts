/**
 * The three slots the inbox page mounts and WP7 fills in: `ThreadPanel` (features/thread),
 * `BulkBar` (features/bulk) and `JobPanel` (features/jobs). The props below are final.
 *
 * Shared pieces they build on (all written by WP6):
 *  - `@/api/models`          wire type aliases (Inbox, Section, ThreadSummary, Action, Run, ...)
 *  - `@/api/keys`            `queryKeys` for every query
 *  - `@/api/hooks`           `useInbox`, `useActions`, `useThreadDetail`, `usePipelineSteps`, `useRun`, `useStatus`, ...
 *  - `@/api/mutations`       `useApiMutation`, `useThreadMutation`, and ready writes: `useArchive`, `useTrash`,
 *                            `useConfirmClassification`, `useChangeLabels`, `useMoveThreads`, `useRunAction`,
 *                            `useClassifyAll`, `useSendReply`, `useSendForward`, `useCreateLabel`, `useCancelRun`,
 *                            plus `summarizeResults` and `resultToast` for per-thread results
 *  - `@/components/ui/toast` `useToast()`
 *  - `@/components/ui/*`     Button, IconButton, Dialog, ConfirmDialog, Sheet, Menu, Badge, Spinner, Input, ...
 *  - `@/components/ui/action-icons`  `iconForAction`, `ICON_CHOICES`
 */
import type { Action, Label, Section, ThreadSummary } from "@/api/models";

/**
 * Asks the open thread to focus its reply box. Reply sets `target: "reply"`; Forward sets
 * `"forward"`, which also switches the box to forward mode. `nonce` goes up on every click, so
 * clicking Reply again on an already open thread focuses the box again.
 */
export interface ThreadFocus {
  target: "reply" | "forward";
  nonce: number;
}

/**
 * Props of `ThreadPanel` (guide 9.3). The inbox page mounts it under the row whose subject was
 * clicked, and unmounts it on close. Each section's copy of a thread mounts its own panel.
 *
 * The panel loads the thread itself with `useThreadDetail(thread.id)`, shows each message as a
 * card (text nodes only), and offers the reply box. Sending uses `useSendReply` / `useSendForward`;
 * the answer carries no text, so the panel reloads the thread. Bodies are not kept after unmount.
 */
export interface ThreadPanelProps {
  /** The row's thread, as the inbox has it (subject, sender, chips, organize stage). */
  thread: ThreadSummary;
  /** The section this copy of the row is in. */
  sectionKey: string;
  /** Set when Reply or Forward opened the panel: focus the reply box (and switch to forward). */
  focus: ThreadFocus | null;
  /** Close the panel. The panel renders its own close button and calls this on Escape. */
  onClose: () => void;
}

/** One checked thread, and the section it was checked in (Confirm needs that section's AI label). */
export interface BulkSelectionItem {
  threadId: string;
  sectionKey: string;
}

/**
 * Props of `BulkBar` (guide 9.4). Mounted in a sticky container only while at least one thread is
 * checked. The inbox page owns the selection; the bar reads it and reports back.
 *
 * Rules the bar applies: Confirm only when every item's section is an AI section (`kind === "ai"`,
 * the AI label is `section.label_id`); actions are the intersection of `section.action_ids` over
 * the items' sections, resolved through `actions`, skipping forced `apply-to-jobs` (one email
 * only) and any with `visibility.type === "top_bar"`; Delete asks once with the count; failed
 * rows stay checked (`onRetain`).
 */
export interface BulkBarProps {
  /** One entry per distinct checked thread, in the order they were checked. */
  items: readonly BulkSelectionItem[];
  /** All sections in display order (for each item's `action_ids` and AI label). */
  sections: readonly Section[];
  /** All Gmail labels, for Move to group, Add label and Remove label. */
  labels: readonly Label[];
  /** Every action the server returned (use `iconForAction` for icons). */
  actions: readonly Action[];
  /** Thread summaries by ID, for counts and subjects. */
  threads: Readonly<Record<string, ThreadSummary>>;
  /** False when Claude is not connected: skill actions must be disabled with that reason. */
  runnerReady: boolean;
  /** Uncheck everything. */
  onClear: () => void;
  /** Keep only these threads checked (the ones that failed). Call after a bulk write. */
  onRetain: (threadIds: readonly string[]) => void;
}

/**
 * Props of `JobPanel` (guide 10.7), the side panel behind Apply to jobs. The inbox page mounts it
 * only while it is open, so it is always open when mounted: render a `Sheet` with `open` true and
 * call `onClose` from `onOpenChange(false)`. One email at a time.
 *
 * The form starts the run with `useRunAction()`: `{ action_id: action.id, thread_ids: [thread.id],
 * section_key: sectionKey, args }`. The panel closes itself (via `onClose`) once the run starts.
 */
export interface JobPanelProps {
  thread: ThreadSummary;
  sectionKey: string;
  /** The `apply-to-jobs` action. */
  action: Action;
  /** The `list-job-postings` action, or null when the owner has none. Run it from the form. */
  listPostingsAction: Action | null;
  /** False when Claude is not connected: disable Start with that reason. */
  runnerReady: boolean;
  onClose: () => void;
}
