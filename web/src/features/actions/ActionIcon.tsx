import { createElement } from "react";
import { iconForAction } from "@/components/ui/action-icons";
import type { Action } from "@/api/models";

/** An action's icon. Built with `createElement` because the icon is looked up by name. */
export function ActionIcon({ action, className }: { action: Pick<Action, "icon" | "key">; className?: string }) {
  return createElement(iconForAction(action), { "aria-hidden": true, className, strokeWidth: 1.75 });
}
