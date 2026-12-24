import {
  DndContext,
  KeyboardSensor,
  PointerSensor,
  closestCenter,
  useSensor,
  useSensors,
  type Announcements,
  type DragEndEvent,
} from "@dnd-kit/core";
import { SortableContext, sortableKeyboardCoordinates, useSortable, verticalListSortingStrategy } from "@dnd-kit/sortable";
import { CSS } from "@dnd-kit/utilities";
import { ArrowDown, ArrowUp, GripVertical } from "lucide-react";
import { useLayoutEffect, useMemo, useRef, useState, type ReactNode } from "react";
import { errorMessage } from "@/api/mutations";
import { IconButton } from "@/components/ui/icon-button";
import { cn } from "@/lib/cn";
import { moveItem } from "./reorder";

export interface SortableListProps<T extends { id: string }> {
  /** The saved order. */
  items: readonly T[];
  /** The accessible name of the list. */
  label: string;
  /** What an item is called in announcements. */
  itemName: (item: T) => string;
  /** The row's content, beside the handle and the buttons. */
  renderItem: (item: T, index: number) => ReactNode;
  /** Save the new order. Reject to put the old order back. */
  save: (ids: string[]) => Promise<void>;
  /** A fixed row above the sortable ones, such as Uncategorized. */
  fixedFirst?: ReactNode;
  /** Shown before the first item's number, so numbers continue after fixed rows. */
  startAt?: number;
  rowClassName?: (item: T) => string | undefined;
}

/**
 * A list that can be reordered by dragging, by keyboard (Space to lift, arrows to move, Space to
 * drop) and with Up and Down buttons. Every change is announced. The new order shows while the
 * server saves; if the save fails, the old order comes back with an error.
 */
export function SortableList<T extends { id: string }>({
  items,
  label,
  itemName,
  renderItem,
  save,
  fixedFirst,
  startAt = 1,
  rowClassName,
}: SortableListProps<T>) {
  const [pending, setPending] = useState<string[] | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [status, setStatus] = useState("");
  const focusKey = useRef<string | null>(null);
  const wanted = useRef<string[] | null>(null);
  const saving = useRef(false);
  const busy = pending !== null;

  const byId = useMemo(() => new Map(items.map((item) => [item.id, item])), [items]);
  const order = useMemo(() => {
    const ids = pending ?? items.map((item) => item.id);
    return ids.filter((id) => byId.has(id));
  }, [pending, items, byId]);
  const ordered = order.map((id) => byId.get(id) as T);

  const sensors = useSensors(
    useSensor(PointerSensor, { activationConstraint: { distance: 4 } }),
    useSensor(KeyboardSensor, { coordinateGetter: sortableKeyboardCoordinates }),
  );

  // Moving a row can drop focus in some browsers; put it back on the button that was used.
  useLayoutEffect(() => {
    if (!focusKey.current) return;
    document.querySelector<HTMLElement>(`[data-reorder="${escapeAttr(focusKey.current)}"]`)?.focus();
    focusKey.current = null;
  });

  const nameOf = (id: string | number) => {
    const item = byId.get(String(id));
    return item ? itemName(item) : "Item";
  };
  const place = (ids: readonly string[], id: string | number) => `position ${ids.indexOf(String(id)) + 1} of ${ids.length}`;

  // A move made while an earlier one is still saving is kept: the newest order is saved next.
  const commit = async (next: string[], moved: string) => {
    setError(null);
    setPending(next);
    wanted.current = next;
    setStatus(`${nameOf(moved)} moved to ${place(next, moved)}. Saving.`);
    if (saving.current) return;
    saving.current = true;
    try {
      let saved: string[] | null = null;
      while (wanted.current && wanted.current !== saved) {
        saved = wanted.current;
        await save(saved);
      }
      setStatus(`${nameOf(moved)} is now at ${place(saved ?? next, moved)}. Order saved.`);
    } catch (caught) {
      setError(`${errorMessage(caught)} The previous order is back.`);
      setStatus("Couldn't save the order. The previous order is back.");
    } finally {
      wanted.current = null;
      saving.current = false;
      setPending(null);
    }
  };

  const moveBy = (id: string, delta: -1 | 1) => {
    const from = order.indexOf(id);
    const next = moveItem(order, from, delta);
    if (next.join("\u0000") === order.join("\u0000")) return;
    focusKey.current = `${id}:${delta < 0 ? "up" : "down"}`;
    void commit(next, id);
  };

  const onDragEnd = ({ active, over }: DragEndEvent) => {
    if (!over || active.id === over.id) return;
    const from = order.indexOf(String(active.id));
    const to = order.indexOf(String(over.id));
    if (from < 0 || to < 0) return;
    void commit(moveItem(order, from, to - from), String(active.id));
  };

  const announcements: Announcements = {
    onDragStart: ({ active }) =>
      `Picked up ${nameOf(active.id)}, at ${place(order, active.id)}. Use the arrow keys to move it, Space to drop it, Escape to cancel.`,
    onDragOver: ({ active, over }) => (over ? `${nameOf(active.id)} is over ${place(order, over.id)}.` : undefined),
    onDragEnd: ({ active, over }) =>
      over && over.id !== active.id ? `${nameOf(active.id)} dropped at ${place(order, over.id)}.` : `${nameOf(active.id)} dropped where it was.`,
    onDragCancel: ({ active }) => `Cancelled. ${nameOf(active.id)} is still at ${place(order, active.id)}.`,
  };

  return (
    <div>
      <DndContext
        sensors={sensors}
        collisionDetection={closestCenter}
        onDragEnd={onDragEnd}
        accessibility={{
          announcements,
          screenReaderInstructions: {
            draggable: "To reorder, press Space, move with the arrow keys, then press Space again to drop. Escape cancels.",
          },
        }}
      >
        <SortableContext items={order} strategy={verticalListSortingStrategy}>
          <ul aria-label={label} aria-busy={busy} className="space-y-1.5">
            {fixedFirst}
            {ordered.map((item, index) => (
              <Row
                key={item.id}
                id={item.id}
                name={itemName(item)}
                number={startAt + index}
                isFirst={index === 0}
                isLast={index === ordered.length - 1}
                busy={busy}
                onMove={moveBy}
                className={rowClassName?.(item)}
              >
                {renderItem(item, index)}
              </Row>
            ))}
          </ul>
        </SortableContext>
      </DndContext>
      <div role="status" aria-live="polite" className="sr-only">
        {status}
      </div>
      {busy ? <p className="mt-2 text-xs text-muted">Saving the new order&hellip;</p> : null}
      {error ? (
        <p role="alert" className="mt-2 rounded-lg border border-danger/30 bg-danger/10 px-3 py-2 text-sm text-danger">
          {error}
        </p>
      ) : null}
    </div>
  );
}

/** Escape a value for an attribute selector. jsdom has no `CSS.escape`, so do it by hand. */
function escapeAttr(value: string): string {
  return value.replace(/["\\]/g, "\\$&");
}

interface RowProps {
  id: string;
  name: string;
  number: number;
  isFirst: boolean;
  isLast: boolean;
  busy: boolean;
  onMove: (id: string, delta: -1 | 1) => void;
  className?: string;
  children: ReactNode;
}

function Row({ id, name, number, isFirst, isLast, busy, onMove, className, children }: RowProps) {
  const { attributes, listeners, setNodeRef, setActivatorNodeRef, transform, transition, isDragging } = useSortable({ id, disabled: busy });
  return (
    <li
      ref={setNodeRef}
      style={{ transform: CSS.Transform.toString(transform), transition }}
      className={cn(
        "flex items-center gap-2 rounded-xl border border-border bg-surface-2 py-1.5 pr-2 pl-1",
        isDragging && "relative z-10 border-accent shadow-pop",
        className,
      )}
    >
      <button
        ref={setActivatorNodeRef}
        type="button"
        {...attributes}
        {...listeners}
        aria-label={`Reorder ${name}`}
        className="inline-flex size-8 shrink-0 touch-none items-center justify-center rounded-lg text-muted hover:bg-surface-3 hover:text-text focus-visible:ring-2 focus-visible:ring-accent/60 focus-visible:outline-none"
      >
        <GripVertical aria-hidden className="size-4" />
      </button>
      <span aria-hidden className="w-5 shrink-0 text-right text-xs text-muted tabular-nums">
        {number}
      </span>
      <div className="min-w-0 flex-1">{children}</div>
      <div className="flex shrink-0">
        <IconButton
          icon={ArrowUp}
          label={`Move ${name} up`}
          data-reorder={`${id}:up`}
          unavailableReason={isFirst ? "already first" : undefined}
          onClick={() => onMove(id, -1)}
        />
        <IconButton
          icon={ArrowDown}
          label={`Move ${name} down`}
          data-reorder={`${id}:down`}
          unavailableReason={isLast ? "already last" : undefined}
          onClick={() => onMove(id, 1)}
        />
      </div>
    </li>
  );
}
