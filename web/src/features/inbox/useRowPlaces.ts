import { useSyncExternalStore } from "react";
import { buttonCapacity, DEFAULT_ROW_BUTTONS } from "./rowlayout";

function subscribe(listener: () => void): () => void {
  window.addEventListener("resize", listener);
  return () => window.removeEventListener("resize", listener);
}

/** How many buttons a row shows: the "Buttons on each row" setting, cut down when a narrow phone cannot fit them. */
export function useRowPlaces(setting: number | undefined): number {
  const width = useSyncExternalStore(subscribe, () => window.innerWidth);
  return Math.min(setting ?? DEFAULT_ROW_BUTTONS, buttonCapacity(width));
}
