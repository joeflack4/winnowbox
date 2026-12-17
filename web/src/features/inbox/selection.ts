import { useCallback, useMemo, useState } from "react";
import type { BulkSelectionItem } from "./slots";

/**
 * The checked rows. Selection is by thread, across sections: a thread checked in one section
 * shows as checked in its other sections too, and counts once. It also remembers the section the
 * thread was checked in, because Confirm acts on THAT section's AI label (guide 9.4).
 */
export interface Selection {
  /** Distinct checked threads, in the order they were checked. */
  items: readonly BulkSelectionItem[];
  has: (threadId: string) => boolean;
  /** Check or uncheck a thread, checked in this section. */
  toggle: (threadId: string, sectionKey: string) => void;
  /** Check (`on`) or uncheck all of these threads at once, checked in this section. Others are left alone. */
  setMany: (threadIds: readonly string[], sectionKey: string, on: boolean) => void;
  clear: () => void;
  /** Keep only these threads checked. */
  retain: (threadIds: readonly string[]) => void;
  /** Drop threads that no longer exist. */
  prune: (existing: (threadId: string) => boolean) => void;
}

export function useSelection(): Selection {
  // A Map keeps insertion order, so `items` is in check order.
  const [checked, setChecked] = useState<ReadonlyMap<string, string>>(new Map());

  const toggle = useCallback((threadId: string, sectionKey: string) => {
    setChecked((previous) => {
      const next = new Map(previous);
      if (next.has(threadId)) next.delete(threadId);
      else next.set(threadId, sectionKey);
      return next;
    });
  }, []);
  const setMany = useCallback((threadIds: readonly string[], sectionKey: string, on: boolean) => {
    setChecked((previous) => {
      const next = new Map(previous);
      for (const id of threadIds) {
        if (!on) next.delete(id);
        else if (!next.has(id)) next.set(id, sectionKey);
      }
      return next;
    });
  }, []);
  const clear = useCallback(() => setChecked(new Map()), []);
  const retain = useCallback((threadIds: readonly string[]) => {
    const keep = new Set(threadIds);
    setChecked((previous) => new Map([...previous].filter(([id]) => keep.has(id))));
  }, []);
  const prune = useCallback((existing: (threadId: string) => boolean) => {
    setChecked((previous) => {
      const next = new Map([...previous].filter(([id]) => existing(id)));
      return next.size === previous.size ? previous : next;
    });
  }, []);

  const items = useMemo(() => [...checked].map(([threadId, sectionKey]) => ({ threadId, sectionKey })), [checked]);
  const has = useCallback((threadId: string) => checked.has(threadId), [checked]);
  return useMemo(() => ({ items, has, toggle, setMany, clear, retain, prune }), [items, has, toggle, setMany, clear, retain, prune]);
}
