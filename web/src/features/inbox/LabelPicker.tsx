import { Plus, Search } from "lucide-react";
import { Popover } from "radix-ui";
import { useEffect, useId, useMemo, useRef, useState, type KeyboardEvent, type ReactNode } from "react";
import type { Label, ThreadSummary } from "@/api/models";
import { errorMessage, summarizeResults, useChangeLabels, useCreateLabel } from "@/api/mutations";
import { Button } from "@/components/ui/button";
import { Checkbox } from "@/components/ui/checkbox";
import { Input } from "@/components/ui/input";
import { Spinner } from "@/components/ui/spinner";
import { newLabelProblem } from "@/features/bulk/selection-rules";
import { cn } from "@/lib/cn";

/** With more labels than this the list gets a search box. */
export const SEARCH_FROM = 8;

const byName = (a: Label, b: Label) => a.name.localeCompare(b.name, undefined, { sensitivity: "base" });

export type TickState = "all" | "some" | "none";

/** How many of the threads carry each label ID. */
export function labelCounts(threadIds: readonly string[], threads: Readonly<Record<string, ThreadSummary | undefined>>): Map<string, number> {
  const counts = new Map<string, number>();
  for (const id of new Set(threadIds)) for (const labelId of new Set(threads[id]?.label_ids ?? [])) counts.set(labelId, (counts.get(labelId) ?? 0) + 1);
  return counts;
}

export interface PickerRow {
  label: Label;
  state: TickState;
}

/**
 * The labels the menu lists: every user label that is not an AI label (priority labels included), plus an AI
 * label only while some chosen email has it (it can only be unticked). Sorted by name.
 */
export function pickerRows(labels: readonly Label[], counts: ReadonlyMap<string, number>, total: number): PickerRow[] {
  return labels
    .filter((label) => !label.is_ai || (counts.get(label.id) ?? 0) > 0)
    .sort(byName)
    .map((label) => {
      const on = counts.get(label.id) ?? 0;
      return { label, state: on === 0 ? "none" : on >= total ? "all" : "some" };
    });
}

/** What clicking a row asks for: "some" applies the label to all; an AI label can only go. */
export function wantedAfterClick(row: PickerRow): boolean {
  return row.label.is_ai ? false : row.state !== "all";
}

/**
 * Changes labels one request at a time, as the owner clicks. A label shows as busy from its click until Gmail
 * has answered; clicks on a label that is queued or in flight settle on the last choice; a failure puts the
 * tick back (the cache only changes from the server's answer) and keeps the message. One request at a time,
 * so no answer can undo another.
 */
export function useLabelQueue(threadIds: readonly string[]) {
  const change = useChangeLabels();
  const ids = useRef(threadIds);
  useEffect(() => {
    ids.current = threadIds;
  });
  const wanted = useRef(new Map<string, boolean>());
  const running = useRef(false);
  const [display, setDisplay] = useState<ReadonlyMap<string, boolean>>(new Map());
  const [error, setError] = useState<string | null>(null);

  const pump = async () => {
    if (running.current) return;
    running.current = true;
    try {
      while (wanted.current.size > 0) {
        const [labelId, on] = wanted.current.entries().next().value as [string, boolean];
        wanted.current.delete(labelId);
        try {
          const answer = await change.mutateAsync({
            thread_ids: [...new Set(ids.current)],
            add: on ? [labelId] : [],
            remove: on ? [] : [labelId],
          });
          // The request itself worked; Gmail may still have refused some emails (the answer lists each one).
          const { ok, failed, firstError } = summarizeResults(answer.results);
          const reason = firstError ?? "Gmail did not make the change.";
          setError(failed === 0 ? null : ok > 0 ? `${failed} of ${ok + failed} emails did not change: ${reason}` : reason);
        } catch (failure) {
          setError(errorMessage(failure));
        }
        if (!wanted.current.has(labelId)) {
          setDisplay((previous) => {
            const next = new Map(previous);
            next.delete(labelId);
            return next;
          });
        }
      }
    } finally {
      running.current = false;
    }
  };

  const toggle = (labelId: string, on: boolean) => {
    wanted.current.set(labelId, on);
    setDisplay((previous) => new Map(previous).set(labelId, on));
    void pump();
  };

  return { display, error, toggle };
}

export interface LabelPickerProps {
  labels: readonly Label[];
  threadIds: readonly string[];
  threads: Readonly<Record<string, ThreadSummary | undefined>>;
  /** Names the group for assistive technology, e.g. "Labels for Invoice 2041" or "Labels for 3 emails". */
  title: string;
}

/**
 * The Label menu's body: a ticked list of labels. Ticking adds a label to the email (or to all the chosen
 * ones) and unticking removes it, at once, with no Save. Three states for several emails: all, some, none;
 * clicking "some" applies the label to all. Search from 9 labels; "Create label" makes one and adds it.
 */
export function LabelPicker({ labels, threadIds, threads, title }: LabelPickerProps) {
  const queue = useLabelQueue(threadIds);
  const createLabel = useCreateLabel();
  const [query, setQuery] = useState("");
  const [name, setName] = useState("");
  const [problem, setProblem] = useState<string | null>(null);
  const listRef = useRef<HTMLDivElement>(null);
  const nameId = useId();
  const total = new Set(threadIds).size;

  const rows = useMemo(() => pickerRows(labels, labelCounts(threadIds, threads), total), [labels, threadIds, threads, total]);
  const shown = rows.filter(({ label }) => label.name.toLowerCase().includes(query.trim().toLowerCase()));

  const create = async () => {
    const bad = newLabelProblem(name, labels);
    setProblem(bad);
    if (bad) return;
    try {
      const created = await createLabel.mutateAsync({ name: name.trim() });
      setName("");
      queue.toggle(created.id, true);
    } catch (failure) {
      setProblem(errorMessage(failure));
    }
  };

  const move = (event: KeyboardEvent<HTMLElement>) => {
    if (event.key !== "ArrowDown" && event.key !== "ArrowUp") return;
    const all = [...(event.currentTarget.querySelectorAll<HTMLElement>("input[type=checkbox]:not(:disabled), input[type=search]"))];
    const at = all.indexOf(document.activeElement as HTMLElement);
    if (at < 0 && event.key === "ArrowUp") return;
    event.preventDefault();
    all[Math.max(0, Math.min(all.length - 1, at + (event.key === "ArrowDown" ? 1 : -1)))]?.focus();
  };

  return (
    // eslint-disable-next-line jsx-a11y/no-noninteractive-element-interactions -- arrow keys move between the ticks
    <div role="group" aria-label={title} onKeyDown={move} className="w-64 max-w-[calc(100vw-2rem)]">
      {rows.length > SEARCH_FROM ? (
        <div className="relative mb-1.5">
          <Search aria-hidden className="pointer-events-none absolute top-1/2 left-2.5 size-3.5 -translate-y-1/2 text-muted" />
          <Input
            type="search"
            aria-label="Search labels"
            placeholder="Search labels"
            value={query}
            onChange={(event) => setQuery(event.target.value)}
            className="h-8 pl-8 text-sm"
          />
        </div>
      ) : null}

      <div ref={listRef} className="max-h-64 overflow-y-auto">
        {shown.length === 0 ? <p className="px-2 py-2 text-sm text-muted">{rows.length === 0 ? "No labels yet." : "No label matches."}</p> : null}
        <ul className="m-0 list-none p-0">
          {shown.map(({ label, state }) => {
            const busy = queue.display.has(label.id);
            const checked = busy ? queue.display.get(label.id) === true : state === "all";
            return (
              <li key={label.id} className="flex items-center gap-1 rounded-lg px-2 hover:bg-surface-3 has-[:focus-visible]:bg-surface-3">
                <label className="flex min-w-0 flex-1 cursor-pointer items-center gap-2.5 py-1.5 text-sm text-text max-sm:min-h-10">
                  <Checkbox
                    checked={checked}
                    indeterminate={!busy && state === "some"}
                    aria-busy={busy || undefined}
                    onChange={() => queue.toggle(label.id, busy ? !checked : wantedAfterClick({ label, state }))}
                  />
                  <span className={cn("min-w-0 flex-1 truncate", label.is_ai && "text-ai")}>{label.name}</span>
                  {label.is_ai ? <span className="text-xs text-muted">AI</span> : null}
                  {!busy && state === "some" ? <span className="text-xs text-muted">some</span> : null}
                </label>
                {busy ? (
                  <span role="status" className="inline-flex shrink-0 items-center">
                    <Spinner className="size-3.5" />
                    <span className="sr-only">Saving {label.name}</span>
                  </span>
                ) : null}
              </li>
            );
          })}
        </ul>
      </div>

      {queue.error ? (
        <p role="alert" className="mt-1 rounded-lg bg-danger/10 px-2 py-1.5 text-xs text-danger">
          {queue.error} The tick went back.
        </p>
      ) : null}

      <div className="mt-1.5 border-t border-border pt-1.5">
        <label htmlFor={nameId} className="sr-only">
          New label name
        </label>
        <div className="flex gap-1.5">
          <Input
            id={nameId}
            value={name}
            maxLength={100}
            autoComplete="off"
            placeholder="New label"
            aria-invalid={problem ? true : undefined}
            onChange={(event) => {
              setName(event.target.value);
              setProblem(null);
            }}
            onKeyDown={(event) => {
              if (event.key === "Enter") {
                event.preventDefault();
                void create();
              }
            }}
            className="h-8 min-w-0 flex-1 text-sm"
          />
          <Button size="sm" loading={createLabel.isPending} onClick={() => void create()}>
            <Plus aria-hidden className="size-3.5" />
            Create label
          </Button>
        </div>
        {problem ? (
          <p role="alert" className="mt-1 text-xs text-danger">
            {problem}
          </p>
        ) : null}
      </div>
    </div>
  );
}

/** The popover frame for the picker: where it sits, how it looks. Put it inside a `Popover.Root`. */
export function LabelPopoverContent({
  children,
  label,
  onCloseAutoFocus,
  onInteractOutside,
}: {
  children: ReactNode;
  /** The dialog's accessible name. */
  label: string;
  onCloseAutoFocus?: (event: Event) => void;
  onInteractOutside?: (event: Event) => void;
}) {
  return (
    <Popover.Portal>
      <Popover.Content
        align="end"
        sideOffset={6}
        collisionPadding={8}
        updatePositionStrategy="always"
        aria-label={label}
        onCloseAutoFocus={onCloseAutoFocus}
        onInteractOutside={onInteractOutside}
        className="animate-fade-in z-[80] rounded-xl border border-border-strong bg-surface-2 p-2 shadow-pop"
      >
        {children}
      </Popover.Content>
    </Popover.Portal>
  );
}
