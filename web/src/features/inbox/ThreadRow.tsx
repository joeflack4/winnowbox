import type { Action, Label, RunSummary, Section, ThreadSummary } from "@/api/models";
import { Badge } from "@/components/ui/badge";
import { Checkbox } from "@/components/ui/checkbox";
import { Spinner } from "@/components/ui/spinner";
import { ThreadPanel } from "@/features/thread";
import { cn } from "@/lib/cn";
import { ChevronRight } from "lucide-react";
import { useEffect, useRef } from "react";
import { chipView, formatRowDate, senderView } from "./format";
import { anchorValue } from "./LabelMenuHost";
import { RowActions } from "./RowActions";
import type { ThreadFocus } from "./slots";

export interface ThreadRowProps {
  thread: ThreadSummary;
  section: Section;
  actions: readonly Action[];
  runnerReady: boolean;
  selected: boolean;
  pending: boolean;
  /** An active run that includes this thread, if any. */
  run: RunSummary | undefined;
  /** Whether this copy of the thread is open, and the focus request that opened it. */
  open: boolean;
  focus: ThreadFocus | null;
  onToggleSelect: () => void;
  onToggleOpen: () => void;
  onInvoke: (action: Action) => void;
  onOpenRun: (runId: string) => void;
  /** Every label (for Move to group and the Label menu), and how many buttons the row may show. */
  labels: readonly Label[];
  places: number;
  onArchive: () => void;
  onDelete: () => void;
  onMove: (label: Label | null) => void;
  onToggleLabels: () => void;
  onStopIgnoring?: () => void;
}

/** One row (guide 9.2): checkbox, subject, sender, chips, working badge, action buttons; the thread opens under it. */
export function ThreadRow({
  thread,
  section,
  actions,
  runnerReady,
  selected,
  pending,
  run,
  open,
  focus,
  onToggleSelect,
  onToggleOpen,
  onInvoke,
  onOpenRun,
  labels,
  places,
  onArchive,
  onDelete,
  onMove,
  onToggleLabels,
  onStopIgnoring,
}: ThreadRowProps) {
  const subject = thread.subject.trim() || "(no subject)";
  const sender = senderView(thread);
  const itemRef = useRef<HTMLLIElement>(null);
  const downAt = useRef<{ x: number; y: number } | null>(null);
  const wasOpen = useRef(open);
  // When the email opens, bring it into view under the sticky header (a phone shows little of the page).
  useEffect(() => {
    if (open && !wasOpen.current) {
      itemRef.current?.scrollIntoView({ block: "start", behavior: "auto" });
    }
    wasOpen.current = open;
  }, [open]);
  return (
    <li
      ref={itemRef}
      data-testid={`row-${section.key}-${thread.id}`}
      aria-busy={pending || undefined}
      className={cn("animate-rise relative scroll-mt-[calc(var(--app-header-h)+1rem)] sm:scroll-mt-[calc(var(--app-header-h)+5rem)] border-b border-border/60 last:border-b-0", selected && "bg-accent/[0.06]")}
    >
      {selected ? <span aria-hidden className="absolute inset-y-0 left-0 w-0.5 bg-accent" /> : null}
      <div className={cn("flex flex-wrap items-start gap-x-3 gap-y-1 px-3 py-2.5 transition-colors hover:bg-surface-2/60", pending && "opacity-70")}>
        <Checkbox
          aria-label={`Select ${subject}`}
          checked={selected}
          disabled={pending}
          onChange={onToggleSelect}
          className="mt-[0.2rem]"
        />
        <div className="flex min-w-0 flex-1 basis-48 items-start gap-2">
          {/* The whole text area opens the email: the subject button's ::after covers it (a stretched button), so
              a tap on the sender, the date or empty space counts, and the button's name stays just the subject.
              Nothing interactive is nested; the working badge and spinner sit above the cover. */}
          <div
            className={cn(
              "group relative -my-1 flex min-h-11 min-w-0 flex-1 items-start gap-2 rounded-lg px-1.5 py-1 transition-colors",
              "hover:bg-surface-2 active:bg-surface-3 has-[button:focus-visible]:ring-2 has-[button:focus-visible]:ring-accent/50",
            )}
          >
            <ChevronRight
              aria-hidden
              className={cn("mt-0.5 size-4 shrink-0 text-muted transition-transform group-hover:text-text", open && "rotate-90 text-accent")}
            />
            <div className="min-w-0 flex-1">
              <button
                type="button"
                aria-expanded={open}
                onPointerDown={(event) => (downAt.current = { x: event.clientX, y: event.clientY })}
                onClick={(event) => {
                  // A drag across the row (selecting, or a swipe that ends in a click) is not a tap.
                  const start = downAt.current;
                  downAt.current = null;
                  if (start && event.detail > 0 && Math.hypot(event.clientX - start.x, event.clientY - start.y) > 8) return;
                  onToggleOpen();
                }}
                className="block min-h-7 max-w-full cursor-pointer truncate leading-7 text-left font-medium text-text group-hover:text-accent-strong after:absolute after:inset-0 after:content-[''] focus-visible:outline-none"
              >
                {subject}
              </button>
              <div className="mt-0.5 flex min-w-0 flex-wrap items-center gap-x-2 gap-y-1 text-xs text-muted">
                <span className="max-w-[18rem] truncate" title={sender.full}>
                  <span aria-hidden>{sender.text}</span>
                  <span className="sr-only">{sender.full}</span>
                </span>
                <span aria-hidden>·</span>
                <time dateTime={thread.last_date} className="tabular-nums">
                  {formatRowDate(thread.last_date)}
                </time>
                {thread.chips.map((chip) => {
                  const view = chipView(chip);
                  return (
                    <Badge key={chip} tone={view.tone} title={view.title}>
                      {view.text}
                    </Badge>
                  );
                })}
              </div>
            </div>
          </div>
          {pending ? (
            <span className="mt-2 inline-flex shrink-0 items-center" role="status">
              <Spinner />
              <span className="sr-only">Updating</span>
            </span>
          ) : null}
          {run ? (
            <button
              type="button"
              onClick={() => onOpenRun(run.id)}
              aria-label={run.status === "queued" ? "Queued: show run details" : "Working: show run details"}
              className="mt-1.5 inline-flex shrink-0 items-center gap-1 rounded-md bg-accent/15 px-1.5 py-0.5 text-[0.6875rem] font-medium text-accent hover:bg-accent/25 max-sm:min-h-8"
            >
              {run.status === "queued" ? null : <Spinner className="size-3 text-current" />}
              {run.status === "needs_input" ? "Needs input" : run.status === "queued" ? "Queued" : "Working"}
            </button>
          ) : null}
        </div>
        <div className="ml-auto max-sm:basis-full max-sm:pl-[1.875rem]">
          <RowActions
            thread={thread}
            rowKey={anchorValue(section.key, thread.id)}
            actions={actions}
            labels={labels}
            runnerReady={runnerReady}
            pending={pending}
            places={places}
            onInvoke={onInvoke}
            onArchive={onArchive}
            onDelete={onDelete}
            onMove={onMove}
            onToggleLabels={onToggleLabels}
            onStopIgnoring={onStopIgnoring}
          />
        </div>
      </div>
      {open ? (
        <div className="px-3 pb-3 sm:pl-10">
          <ThreadPanel thread={thread} sectionKey={section.key} focus={focus} onClose={onToggleOpen} />
        </div>
      ) : null}
    </li>
  );
}
