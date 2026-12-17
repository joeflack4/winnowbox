import { useSyncExternalStore } from "react";

const QUERY = "(min-width: 640px)";

function subscribe(listener: () => void): () => void {
  if (typeof window.matchMedia !== "function") return () => undefined;
  const list = window.matchMedia(QUERY);
  list.addEventListener("change", listener);
  return () => list.removeEventListener("change", listener);
}

/** True on a tablet or desktop (640 px and wider). Phones put the bulk bar at the bottom, wider windows at the top. */
export function useWide(): boolean {
  return useSyncExternalStore(subscribe, () => typeof window.matchMedia === "function" && window.matchMedia(QUERY).matches);
}
