import { useContext, useEffect, useRef } from "react";
import { UNSAFE_DataRouterContext, useBlocker } from "react-router-dom";
import { ConfirmDialog } from "@/components/ui/dialog";

/**
 * Warns before the page is left with unsaved changes: on reload or closing the tab (the browser's
 * own prompt) and on any link inside the app (a dialog). The in-app part needs the app's data
 * router, so it is skipped quietly where there is none.
 */
export function NavigationGuard({ when }: { when: boolean }) {
  const inDataRouter = useContext(UNSAFE_DataRouterContext) !== null;

  useEffect(() => {
    if (!when) return;
    const warn = (event: BeforeUnloadEvent) => {
      event.preventDefault();
      event.returnValue = "";
    };
    window.addEventListener("beforeunload", warn);
    return () => window.removeEventListener("beforeunload", warn);
  }, [when]);

  return inDataRouter ? <RouterGuard when={when} /> : null;
}

function RouterGuard({ when }: { when: boolean }) {
  const blocker = useBlocker(when);
  const leaving = useRef(false);
  return (
    <ConfirmDialog
      open={blocker.state === "blocked"}
      onOpenChange={(open) => {
        if (!open && !leaving.current && blocker.state === "blocked") blocker.reset();
      }}
      title="Leave without saving?"
      description="You have changes to the rules that aren't saved. If you leave now they are lost."
      confirmLabel="Leave without saving"
      onConfirm={() => {
        leaving.current = true;
        if (blocker.state === "blocked") blocker.proceed();
      }}
    />
  );
}
