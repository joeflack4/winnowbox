import { useCallback } from "react";

/** A ref for a bar along the bottom of the screen: the help robot sits above it (`index.css`). */
export function useBottomBar() {
  return useCallback((bar: HTMLElement | null) => {
    if (!bar) return;
    const root = document.documentElement.style;
    const measure = () => root.setProperty("--bottom-bar", `${bar.offsetHeight}px`);
    measure();
    const observer = typeof ResizeObserver === "undefined" ? null : new ResizeObserver(measure);
    observer?.observe(bar);
    return () => {
      observer?.disconnect();
      root.removeProperty("--bottom-bar");
    };
  }, []);
}
