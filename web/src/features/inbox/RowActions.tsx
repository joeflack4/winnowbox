import { Copy, Ellipsis } from "lucide-react";
import type { LucideIcon } from "lucide-react";
import type { Action, ThreadSummary } from "@/api/models";
import { iconForAction } from "@/components/ui/action-icons";
import { IconButton } from "@/components/ui/icon-button";
import { Menu, MenuContent, MenuItem, MenuTrigger } from "@/components/ui/menu";

/** Buttons shown on a row before the rest go into the ellipsis menu (guide 9.2). */
export const MAX_ROW_BUTTONS = 5;

export const CLAUDE_OFF_REASON = "Claude is not connected";

export interface ActionView {
  label: string;
  icon: LucideIcon;
  /** Set when the action cannot be used right now; the button stays focusable with this tooltip. */
  unavailableReason?: string;
}

/** How an action looks on a row: its icon and label, adjusted for Organize's copy stage and for a missing runner. */
export function actionView(action: Action, thread: ThreadSummary, runnerReady: boolean): ActionView {
  if (action.handler === "organize_hierarchy" && thread.organize_stage === "copy" && thread.organize_text) {
    return { label: "Copy hierarchy", icon: Copy };
  }
  return {
    label: action.label,
    icon: iconForAction(action),
    unavailableReason: action.kind === "skill" && !runnerReady ? CLAUDE_OFF_REASON : undefined,
  };
}

export interface RowActionsProps {
  thread: ThreadSummary;
  /** In the server's order (`section.action_ids`). */
  actions: readonly Action[];
  runnerReady: boolean;
  /** True while a write on this row is in flight. */
  pending: boolean;
  onInvoke: (action: Action) => void;
}

/** Up to 5 icon buttons in the server's order, then an ellipsis menu listing every action. */
export function RowActions({ thread, actions, runnerReady, pending, onInvoke }: RowActionsProps) {
  const shown = actions.slice(0, MAX_ROW_BUTTONS);
  return (
    <div role="group" aria-label={`Actions for ${thread.subject || "(no subject)"}`} className="flex items-center gap-0.5">
      {shown.map((action) => {
        const view = actionView(action, thread, runnerReady);
        return (
          <IconButton
            key={action.id}
            icon={view.icon}
            label={view.label}
            unavailableReason={view.unavailableReason}
            disabled={pending}
            onClick={() => onInvoke(action)}
          />
        );
      })}
      {actions.length > MAX_ROW_BUTTONS ? (
        <Menu>
          <MenuTrigger asChild>
            <IconButton icon={Ellipsis} label="More actions" disabled={pending} />
          </MenuTrigger>
          <MenuContent>
            {actions.map((action) => {
              const view = actionView(action, thread, runnerReady);
              return (
                <MenuItem
                  key={action.id}
                  icon={view.icon}
                  disabled={Boolean(view.unavailableReason)}
                  hint={view.unavailableReason}
                  tone={action.handler === "trash" ? "danger" : "default"}
                  onSelect={() => onInvoke(action)}
                >
                  {view.label}
                </MenuItem>
              );
            })}
          </MenuContent>
        </Menu>
      ) : null}
    </div>
  );
}
