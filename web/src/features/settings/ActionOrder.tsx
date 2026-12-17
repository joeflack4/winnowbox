import { useQueryClient } from "@tanstack/react-query";
import { Lock } from "lucide-react";
import { useActions } from "@/api/hooks";
import { queryKeys } from "@/api/keys";
import type { Action } from "@/api/models";
import { useReorderActions } from "@/api/mutations";
import { Badge } from "@/components/ui/badge";
import { ActionIcon } from "@/features/actions/ActionIcon";
import { whereText } from "@/features/actions/where";
import { Gate } from "./parts";
import { SortableList } from "./SortableList";

/** How many of a row's actions show as buttons. */
export const BUTTON_SLOTS = 5;

function ActionName({ action }: { action: Action }) {
  return (
    <span className="flex min-w-0 items-center gap-2">
      <ActionIcon action={action} className="size-4 shrink-0 text-muted" />
      <span className="truncate text-sm">{action.label}</span>
    </span>
  );
}

/** The owner's action order, with the forced-first actions in their own fixed group. */
export function ActionOrder() {
  const actions = useActions();
  return (
    <Gate query={actions} what="the actions" rows={4}>
      {(all) => <ActionOrderBody actions={all} />}
    </Gate>
  );
}

function ActionOrderBody({ actions }: { actions: Action[] }) {
  const client = useQueryClient();
  const reorder = useReorderActions();
  const forced = actions.filter((action) => action.forced).sort((a, b) => a.position - b.position);
  // Drafts are in the order too (the server needs every id) but never take a button place.
  const owned = actions.filter((action) => !action.forced).sort((a, b) => a.position - b.position);
  const buttonIds = new Set(owned.filter((action) => !action.draft).slice(0, BUTTON_SLOTS).map((action) => action.id));

  const save = async (ids: string[]) => {
    const result = await reorder.mutateAsync({ ids });
    client.setQueryData(queryKeys.actions, result);
  };

  return (
    <div className="space-y-4">
      <div>
        <h3 id="always-first-heading" className="text-sm font-medium text-text">
          Always first
        </h3>
        <p id="always-first-note" className="mt-0.5 mb-2 max-w-prose text-sm text-muted">
          These come first on the rows where they apply, and you can&rsquo;t move them. Each one takes one of the {BUTTON_SLOTS} button places, so on
          those rows only {BUTTON_SLOTS - 1} of the actions below show as buttons.
        </p>
        {forced.length === 0 ? (
          <p className="text-sm text-muted">None.</p>
        ) : (
          <ul aria-labelledby="always-first-heading" aria-describedby="always-first-note" className="space-y-1.5">
            {forced.map((action) => (
              <li key={action.id} className="flex flex-wrap items-center gap-x-3 gap-y-1 rounded-xl border border-dashed border-border bg-surface px-3 py-2">
                <Lock aria-hidden className="size-3.5 shrink-0 text-muted" />
                <ActionName action={action} />
                <span className="text-xs text-muted">{whereText(action.visibility)}</span>
              </li>
            ))}
          </ul>
        )}
      </div>

      <div>
        <h3 className="text-sm font-medium text-text">Your order</h3>
        <p className="mt-0.5 mb-2 max-w-prose text-sm text-muted">
          The first {BUTTON_SLOTS} published actions show as buttons on a row. The rest are in its &ldquo;more&rdquo; menu. Drafts keep a place here, but never
          show on rows.
        </p>
        {owned.length === 0 ? (
          <p className="text-sm text-muted">No actions yet.</p>
        ) : (
          <SortableList
            items={owned}
            label="Action order"
            itemName={(action) => action.label}
            save={save}
            rowClassName={(action) => (action.draft ? "opacity-80" : undefined)}
            renderItem={(action) => (
              <div className="flex flex-wrap items-center gap-x-2 gap-y-1">
                <ActionName action={action} />
                {buttonIds.has(action.id) ? <Badge tone="accent">Shown as buttons</Badge> : null}
                {action.draft ? <Badge tone="warn">Draft</Badge> : null}
                {action.locked ? <Badge>Locked</Badge> : null}
              </div>
            )}
          />
        )}
      </div>
    </div>
  );
}
