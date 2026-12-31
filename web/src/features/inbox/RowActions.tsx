import { Archive, Copy, Ellipsis, Eye, FolderInput, Tag, Trash2 } from "lucide-react";
import type { LucideIcon } from "lucide-react";
import { skillOffReason, useStatus } from "@/api/hooks";
import type { Status, Action, Label, ThreadSummary } from "@/api/models";
import { iconForAction } from "@/components/ui/action-icons";
import { IconButton } from "@/components/ui/icon-button";
import {
  Menu,
  MenuCheckItem,
  MenuContent,
  MenuItem,
  MenuSeparator,
  MenuTrigger,
} from "@/components/ui/menu";
import { splitRowButtons } from "./rowlayout";

export const CLAUDE_OFF_REASON = "Claude is not connected";

export interface ActionView {
  label: string;
  icon: LucideIcon;
  /** Set when the action cannot be used right now; the button stays focusable with this tooltip. */
  unavailableReason?: string;
}

/** How an action looks on a row: its icon and label, adjusted for Organize's copy stage and for a missing runner. */
export function actionView(
  action: Action,
  thread: ThreadSummary,
  runnerReady: boolean,
  classify?: Status["classify"],
): ActionView {
  if (action.handler === "organize_hierarchy" && thread.organize_stage === "copy" && thread.organize_text) {
    return { label: "Copy hierarchy", icon: Copy };
  }
  return {
    label: action.label,
    icon: iconForAction(action),
    unavailableReason: skillOffReason(action, runnerReady, classify, CLAUDE_OFF_REASON),
  };
}

const byName = (a: Label, b: Label) => a.name.localeCompare(b.name, undefined, { sensitivity: "base" });

/** The group labels a thread can be moved to (not AI labels, not priorities), by name. */
export const groupChoices = (labels: readonly Label[]) => labels.filter((label) => label.groupable && !label.is_ai).sort(byName);

export interface MoveItemsProps {
  labels: readonly Label[];
  /** The thread's current group label IDs (several when it sits in several groups). Empty: Uncategorized. */
  currentIds: ReadonlySet<string>;
  /** Mark the groups and the Uncategorized choice; a bulk selection has no single current group. */
  marked: boolean;
  onMove: (label: Label | null) => void;
}

/** The choices of the Move to group menu: every group, and Uncategorized (removes the group labels). */
export function MoveItems({ labels, currentIds, marked, onMove }: MoveItemsProps) {
  const groups = groupChoices(labels);
  return (
    <>
      <MenuCheckItem checked={marked && currentIds.size === 0} onSelect={() => onMove(null)}>
        Uncategorized
      </MenuCheckItem>
      {groups.length > 0 ? <MenuSeparator /> : null}
      {groups.map((label) => (
        <MenuCheckItem key={label.id} checked={marked && currentIds.has(label.id)} onSelect={() => onMove(label)}>
          {label.name}
        </MenuCheckItem>
      ))}
    </>
  );
}

export interface RowActionsProps {
  thread: ThreadSummary;
  /** A key for this copy of the row; the Label menu finds its anchor with it. */
  rowKey: string;
  /** In the server's order (`section.action_ids`), forced one first. */
  actions: readonly Action[];
  labels: readonly Label[];
  runnerReady: boolean;
  /** True while a write on this row is in flight. */
  pending: boolean;
  /** How many buttons the row may show in all (the setting, cut down on a narrow phone). */
  places: number;
  onInvoke: (action: Action) => void;
  onArchive: () => void;
  onDelete: () => void;
  onMove: (label: Label | null) => void;
  /** Set only in the Ignored section: the row then leads with Stop ignoring. */
  onStopIgnoring?: () => void;
  /** Open or close the Label menu of this row. */
  onToggleLabels: () => void;
}

/** Phone only: hide button number `index` of the actions on the narrowest screens (they stay in the ellipsis). */
const BUTTON = "max-sm:size-9";

/**
 * Right side of a row (guide 9.2): Move to group, Label, Archive, a divider, then the actions, then an ellipsis
 * menu that is always there. `places` buttons are shown in all; whatever does not fit is in the ellipsis menu:
 * the cut-off fixed buttons first, then every action, a line, and Delete.
 */
export function RowActions({
  thread,
  rowKey,
  actions,
  labels,
  runnerReady,
  pending,
  places,
  onInvoke,
  onArchive,
  onDelete,
  onMove,
  onStopIgnoring,
  onToggleLabels,
}: RowActionsProps) {
  const classify = useStatus().data?.classify;
  // Stop ignoring takes one of the places, so the buttons still fit on a phone.
  const split = splitRowButtons(onStopIgnoring ? places - 1 : places, actions);
  const labelShown = split.fixed.includes("label");
  const current = new Set(thread.label_ids.filter((id) => groupChoices(labels).some((label) => label.id === id)));
  const subject = thread.subject || "(no subject)";
  const moveMenu = (
    <MenuContent className="max-h-72 overflow-y-auto">
      <MoveItems labels={labels} currentIds={current} marked onMove={onMove} />
    </MenuContent>
  );

  return (
    <div role="group" aria-label={`Actions for ${subject}`} className="flex items-center gap-0.5">
      {onStopIgnoring ? (
        <IconButton icon={Eye} label="Stop ignoring" disabled={pending} className={BUTTON} onClick={onStopIgnoring} />
      ) : null}
      {split.fixed.includes("move") ? (
        <Menu>
          <MenuTrigger asChild>
            <IconButton icon={FolderInput} label="Move to group" disabled={pending} className={BUTTON} />
          </MenuTrigger>
          {moveMenu}
        </Menu>
      ) : null}
      {labelShown ? (
        <IconButton
          icon={Tag}
          label="Label"
          disabled={pending}
          className={BUTTON}
          aria-haspopup="dialog"
          data-label-anchor={rowKey}
          onClick={onToggleLabels}
        />
      ) : null}
      {split.fixed.includes("archive") ? (
        <IconButton icon={Archive} label="Archive" disabled={pending} className={BUTTON} onClick={onArchive} />
      ) : null}
      {split.fixed.length > 0 && split.actions.length > 0 ? <span aria-hidden className="mx-1 h-5 w-px shrink-0 bg-border" /> : null}
      {split.actions.map((action) => {
        const view = actionView(action, thread, runnerReady, classify);
        return (
          <IconButton
            key={action.id}
            icon={view.icon}
            label={view.label}
            unavailableReason={view.unavailableReason}
            disabled={pending}
            className={BUTTON}
            onClick={() => onInvoke(action)}
          />
        );
      })}
      <Menu>
        <MenuTrigger asChild>
          <IconButton
            icon={Ellipsis}
            label="More actions"
            disabled={pending}
            className={BUTTON}
            data-label-anchor={labelShown ? undefined : rowKey}
          />
        </MenuTrigger>
        <MenuContent className="max-h-80 overflow-y-auto">
          {split.hiddenFixed.includes("label") ? (
            <MenuItem icon={Tag} onSelect={onToggleLabels}>
              Label&hellip;
            </MenuItem>
          ) : null}
          {split.hiddenFixed.includes("archive") ? (
            <MenuItem icon={Archive} onSelect={onArchive}>
              Archive
            </MenuItem>
          ) : null}
          {split.hiddenFixed.length > 0 && actions.length > 0 ? <MenuSeparator /> : null}
          {actions.map((action) => {
            const view = actionView(action, thread, runnerReady, classify);
            return (
              <MenuItem
                key={action.id}
                icon={view.icon}
                disabled={Boolean(view.unavailableReason)}
                hint={view.unavailableReason}
                onSelect={() => onInvoke(action)}
              >
                {view.label}
              </MenuItem>
            );
          })}
          {split.hiddenFixed.length > 0 || actions.length > 0 ? <MenuSeparator /> : null}
          <MenuItem icon={Trash2} tone="danger" onSelect={onDelete}>
            Delete
          </MenuItem>
        </MenuContent>
      </Menu>
    </div>
  );
}
