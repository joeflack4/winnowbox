import type { Action } from "@/api/models";

/** The three fixed row buttons, in their order. They come before every action. */
export type FixedButton = "move" | "label" | "archive";
export const FIXED_BUTTONS: readonly FixedButton[] = ["move", "label", "archive"];

/** The "Buttons on each row" setting: its default and limits (the server checks the same). */
export const DEFAULT_ROW_BUTTONS = 5;
export const MIN_ROW_BUTTONS = 1;
export const MAX_ROW_BUTTONS = 10;

export interface RowSplit {
  /** Fixed buttons that get a place, in order. */
  fixed: FixedButton[];
  /** Action buttons that get a place, in the server's order. */
  actions: Action[];
  /** Fixed buttons that did not fit; the ellipsis menu offers them first. */
  hiddenFixed: FixedButton[];
}

/**
 * Which buttons a row shows when it has `total` places (guide 9.2): the first `total` of Move to group, Label,
 * Archive, then the actions in the server's order (the section's always-first action leads them). A strict
 * cut from the right: with 3 places there are only the fixed buttons; with 1, only Move to group. Every action,
 * shown or not, is in the ellipsis menu, and the cut-off fixed buttons come first in it.
 */
export function splitRowButtons(total: number, actions: readonly Action[]): RowSplit {
  const places = Math.max(MIN_ROW_BUTTONS, Math.min(MAX_ROW_BUTTONS, Math.floor(total)));
  const fixedRoom = Math.min(places, FIXED_BUTTONS.length);
  return {
    fixed: FIXED_BUTTONS.slice(0, fixedRoom),
    actions: actions.slice(0, places - fixedRoom),
    hiddenFixed: FIXED_BUTTONS.slice(fixedRoom),
  };
}

/**
 * How many buttons fit on one line at this window width while each stays at least 36 px wide (phones put the
 * buttons on their own line under the text; the ellipsis and the divider are not counted). Wider windows fit all.
 */
export function buttonCapacity(windowWidth: number): number {
  if (windowWidth >= 640) return MAX_ROW_BUTTONS;
  const room = windowWidth - 24 /* row padding */ - 30 /* indent under the checkbox */ - 36 /* ellipsis */ - 9 /* divider */;
  return Math.max(MIN_ROW_BUTTONS, Math.floor(room / 38));
}
