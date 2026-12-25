import { Popover } from "radix-ui";
import { useEffect, useMemo, useRef } from "react";
import type { Label, ThreadSummary } from "@/api/models";
import { LabelPicker, LabelPopoverContent } from "./LabelPicker";

/** The attribute a row's Label button (or its ellipsis button) carries, so the menu can find where to sit. */
export const anchorValue = (sectionKey: string, threadId: string) => `${encodeURIComponent(sectionKey)}/${threadId}`;

export interface OpenLabelMenu {
  sectionKey: string;
  threadId: string;
  /** The subject when the menu opened, so its name stays the same if the email leaves the inbox meanwhile. */
  subject: string;
}

/**
 * Where the menu may sit: a row scrolled out of view would send the menu off screen (or make it flip back and
 * forth), so an anchor above or below the window is pinned to the window's edge, and the menu stays in reach.
 */
function clampToViewport(rect: DOMRect): DOMRect {
  const top = 56; // the navbar
  const bottom = window.innerHeight - 8;
  if (rect.bottom < top) return new DOMRect(rect.x, top, rect.width, 0);
  if (rect.top > bottom) return new DOMRect(rect.x, bottom, rect.width, 0);
  return rect;
}

function findAnchor(menu: OpenLabelMenu): HTMLElement | null {
  const exact = document.querySelector<HTMLElement>(`[data-label-anchor="${CSS.escape(anchorValue(menu.sectionKey, menu.threadId))}"]`);
  if (exact) return exact;
  // The email moved to another section while the menu was open: follow it to the first copy of its row.
  return document.querySelector<HTMLElement>(`[data-label-anchor$="${CSS.escape(`/${menu.threadId}`)}"]`);
}

/** How long to wait for a row whose change is still being saved: its buttons are off and can't take focus. */
const FOCUS_WAIT_MS = 10_000;

/** Focus the row's button, or the page's main area when the row is gone. */
function returnFocus(menu: OpenLabelMenu, until = Date.now() + FOCUS_WAIT_MS): void {
  const anchor = findAnchor(menu);
  if (anchor instanceof HTMLButtonElement && anchor.disabled && Date.now() < until) {
    setTimeout(() => {
      // The person may have moved on meanwhile: then their focus stays where it is.
      if (document.activeElement === null || document.activeElement === document.body) returnFocus(menu, until);
    }, 50);
    return;
  }
  (anchor ?? document.getElementById("main"))?.focus();
}

/**
 * The Label menu of a row, owned by the inbox page rather than by the row. A row can move to another section or
 * disappear while the owner ticks labels (ticking a group label moves it), and a menu that belonged to the row
 * would close with it. Here the menu stays until the owner closes it: it follows the row to its new place, or
 * stays where it was when the row is gone, and focus stays inside it. When it closes, focus goes back to the
 * row's button, or to the page's main area if that row is gone.
 */
export function LabelMenuHost({
  menu,
  onClose,
  labels,
  thread,
  layoutKey,
}: {
  menu: OpenLabelMenu | null;
  onClose: () => void;
  labels: readonly Label[];
  /** The thread's summary now, or undefined once it has left the inbox. */
  thread: ThreadSummary | undefined;
  /** Changes whenever the rows may have moved (the inbox data), so the menu is placed again. */
  layoutKey: unknown;
}) {
  const last = useRef(new DOMRect(0, 0, 0, 0));
  const sectionKey = menu?.sectionKey;
  const threadId = menu?.threadId;
  const virtual = useMemo(
    () => ({
      getBoundingClientRect: () => {
        const anchor = sectionKey !== undefined && threadId !== undefined ? findAnchor({ sectionKey, threadId, subject: "" }) : null;
        if (anchor) last.current = clampToViewport(anchor.getBoundingClientRect());
        return last.current;
      },
    }),
    [sectionKey, threadId],
  );

  useEffect(() => {
    if (menu) window.dispatchEvent(new Event("resize")); // the floating menu listens to this to sit in the right place
  }, [menu, layoutKey]);

  if (!menu) return null;
  const subject = menu.subject;
  return (
    <Popover.Root open onOpenChange={(open) => !open && onClose()}>
      <Popover.Anchor virtualRef={{ current: virtual }} />
      <LabelPopoverContent
        label="Label menu"
        onCloseAutoFocus={(event) => {
          event.preventDefault();
          returnFocus(menu);
        }}
        onInteractOutside={(event) => {
          // A click on a row's Label button toggles the menu itself; do not close it twice.
          if ((event.target as HTMLElement | null)?.closest("[data-label-anchor]")) event.preventDefault();
        }}
      >
        <LabelPicker labels={labels} threadIds={[menu.threadId]} threads={thread ? { [menu.threadId]: thread } : {}} title={`Labels for ${subject}`} />
      </LabelPopoverContent>
    </Popover.Root>
  );
}
