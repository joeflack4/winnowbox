import type { Action, RunSummary, Section, ThreadSummary } from "@/api/models";
import { Badge } from "@/components/ui/badge";
import { Checkbox } from "@/components/ui/checkbox";
import { Spinner } from "@/components/ui/spinner";
import { ThreadPanel } from "@/features/thread";
import { cn } from "@/lib/cn";
import { chipView, formatRowDate, senderName } from "./format";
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
}: ThreadRowProps) {
  const subject = thread.subject.trim() || "(no subject)";
  return (
    <li
      data-testid={`row-${section.key}-${thread.id}`}
      aria-busy={pending || undefined}
      className={cn("animate-rise relative border-b border-border/60 last:border-b-0", selected && "bg-accent/[0.06]")}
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
        <div className="min-w-0 flex-1 basis-48">
          <div className="flex min-w-0 items-center gap-2">
            <button
              type="button"
              aria-expanded={open}
              onClick={onToggleOpen}
              className="relative min-w-6 truncate text-left font-medium text-text hover:text-accent-strong max-sm:-my-3 max-sm:min-h-11 max-sm:py-3"
            >
              {subject}
            </button>
            {pending ? (
              <span className="inline-flex shrink-0 items-center" role="status">
                <Spinner />
                <span className="sr-only">Updating</span>
              </span>
            ) : null}
            {run ? (
              <button
                type="button"
                onClick={() => onOpenRun(run.id)}
                aria-label="Working: show run details"
                className="inline-flex shrink-0 items-center gap-1 rounded-md bg-accent/15 px-1.5 py-0.5 text-[0.6875rem] font-medium text-accent hover:bg-accent/25"
              >
                <Spinner className="size-3 text-current" />
                {run.status === "needs_input" ? "Needs input" : "Working"}
              </button>
            ) : null}
          </div>
          <div className="mt-0.5 flex min-w-0 flex-wrap items-center gap-x-2 gap-y-1 text-xs text-muted">
            <span className="max-w-[18rem] truncate" title={thread.sender}>
              <span aria-hidden>{senderName(thread.sender)}</span>
              <span className="sr-only">{thread.sender}</span>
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
        <div className="ml-auto max-sm:basis-full max-sm:pl-[1.875rem]">
          <RowActions thread={thread} actions={actions} runnerReady={runnerReady} pending={pending} onInvoke={onInvoke} />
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
