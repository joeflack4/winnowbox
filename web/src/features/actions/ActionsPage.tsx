import { Lock, Pencil, Plus, Rocket, Trash2 } from "lucide-react";
import { useId, useState, type ReactNode } from "react";
import { Link } from "react-router-dom";
import { useActions } from "@/api/hooks";
import type { Action } from "@/api/models";
import { useDeleteAction, useUpdateAction } from "@/api/mutations";
import { Badge } from "@/components/ui/badge";
import { Button, type ButtonProps } from "@/components/ui/button";
import { ConfirmDialog } from "@/components/ui/dialog";
import { useToast } from "@/components/ui/toast";
import { Tooltip } from "@/components/ui/tooltip";
import { Gate, PageHeader } from "@/features/settings/parts";
import { ActionForm } from "./ActionForm";
import { ActionIcon } from "./ActionIcon";
import { whereText } from "./where";

/**
 * A button that can't be used right now. It stays focusable, says why in a tooltip (on hover and
 * on focus) and in a hidden description a screen reader reads, and ignores clicks.
 */
function UnavailableButton({ reason, children, ...props }: ButtonProps & { reason: string }) {
  const reasonId = useId();
  return (
    <>
      <Tooltip content={reason}>
        <Button {...props} aria-disabled="true" aria-describedby={reasonId} onClick={undefined}>
          {children}
        </Button>
      </Tooltip>
      <span id={reasonId} className="sr-only">
        {reason}
      </span>
    </>
  );
}

/** The Actions page: every action, with New, Edit, Publish and Delete. */
export function ActionsPage() {
  const actions = useActions();
  const [editing, setEditing] = useState<Action | "new" | null>(null);

  return (
    <div className="pb-10">
      <PageHeader
        title="Actions"
        intro={
          <>
            Buttons that appear on your emails. Move to group, Label, Archive and Delete are always shown, so they are not listed here. Built in actions are locked. To change which ones show first, use{" "}
            <Link to="/settings" className="text-accent hover:underline">
              Settings
            </Link>
            .
          </>
        }
      />
      <div className="mb-4 flex flex-wrap items-center gap-3">
        <Button variant="primary" onClick={() => setEditing("new")}>
          <Plus aria-hidden className="size-4" />
          New action
        </Button>
        <Link to="/skills" className="text-sm text-accent hover:underline">
          Skill gallery: add a ready-made one
        </Link>
      </div>
      <Gate query={actions} what="the actions" rows={5}>
        {(all) => <ActionList actions={all} onEdit={setEditing} />}
      </Gate>
      {editing ? <ActionForm key={editing === "new" ? "new" : editing.id} action={editing === "new" ? undefined : editing} onClose={() => setEditing(null)} /> : null}
    </div>
  );
}

function ActionList({ actions: everything, onEdit }: { actions: Action[]; onEdit: (action: Action) => void }) {
  const actions = everything.filter((action) => action.handler !== "archive" && action.handler !== "trash");
  const forced = actions.filter((action) => action.forced).sort((a, b) => a.position - b.position);
  const owned = actions.filter((action) => !action.forced).sort((a, b) => a.position - b.position);
  const [deleting, setDeleting] = useState<Action | null>(null);
  const remove = useDeleteAction();
  const { toast } = useToast();

  if (actions.length === 0) {
    return <p className="rounded-xl border border-border bg-surface p-6 text-center text-sm text-muted">No actions yet. Create one with New action.</p>;
  }
  const rows = [...forced.map((action) => ({ action, order: "First" })), ...owned.map((action, index) => ({ action, order: String(index + 1) }))];
  // The rule: an action that runs through the Claude runner (kind "skill") is an AI skill action; one the app does itself
  // (kind "builtin": reply, forward, confirm classification) is a general action.
  const general = rows.filter(({ action }) => action.kind !== "skill");
  const ai = rows.filter(({ action }) => action.kind === "skill");
  const sections = [
    { id: "general-actions", title: "General actions", intro: "Done by Winnowbox itself, in Gmail or in the app. No AI is involved.", rows: general },
    { id: "ai-skill-actions", title: "AI skill actions", intro: "Run a Claude skill through the runner. Each one shows up under Runs while it works.", rows: ai },
  ];

  return (
    <>
      <div data-testid="actions-list" className="space-y-8">
        {sections.map((section) => (
          <section key={section.id} aria-labelledby={section.id} data-testid={section.id}>
            <h2 id={section.id} className="font-serif text-lg font-semibold text-text">
              {section.title}
            </h2>
            <p className="mt-0.5 mb-3 text-sm text-muted">{section.intro}</p>
            {section.rows.length === 0 ? (
              <p className="rounded-xl border border-border bg-surface p-4 text-sm text-muted">None yet.</p>
            ) : (
              <ul aria-labelledby={section.id} className="space-y-2">
                {section.rows.map(({ action, order }) => (
                  <ActionRow key={action.id} action={action} order={order} onEdit={() => onEdit(action)} onDelete={() => setDeleting(action)} />
                ))}
              </ul>
            )}
          </section>
        ))}
      </div>
      <ConfirmDialog
        open={deleting !== null}
        onOpenChange={(open) => !open && setDeleting(null)}
        title={`Delete ${deleting?.label ?? "this action"}?`}
        description="It disappears from every email row. This can't be undone."
        confirmLabel="Delete action"
        onConfirm={() => {
          const target = deleting;
          if (!target) return;
          remove.mutateAsync({ id: target.id }).then(
            () => toast({ title: `Deleted ${target.label}`, tone: "ok" }),
            () => undefined,
          );
        }}
      />
    </>
  );
}

function ActionRow({ action, order, onEdit, onDelete }: { action: Action; order: string; onEdit: () => void; onDelete: () => void }) {
  const update = useUpdateAction();
  const { toast } = useToast();
  const canPublish = Boolean(action.skill?.trim());

  const publish = () =>
    update.mutateAsync({ id: action.id, patch: { draft: false } }).then(
      () => toast({ title: `Published ${action.label}`, tone: "ok" }),
      () => undefined,
    );

  let editButton: ReactNode;
  let deleteButton: ReactNode;
  if (action.locked) {
    editButton = (
      <UnavailableButton size="sm" reason="Built in actions can't be edited." aria-label={`Edit ${action.label}`}>
        <Pencil aria-hidden className="size-3.5" />
        Edit
      </UnavailableButton>
    );
    deleteButton = (
      <UnavailableButton size="sm" variant="danger" reason="Built in actions can't be deleted." aria-label={`Delete ${action.label}`}>
        <Trash2 aria-hidden className="size-3.5" />
        Delete
      </UnavailableButton>
    );
  } else {
    editButton = (
      <Button size="sm" aria-label={`Edit ${action.label}`} onClick={onEdit}>
        <Pencil aria-hidden className="size-3.5" />
        Edit
      </Button>
    );
    deleteButton = (
      <Button size="sm" variant="danger" aria-label={`Delete ${action.label}`} onClick={onDelete}>
        <Trash2 aria-hidden className="size-3.5" />
        Delete
      </Button>
    );
  }

  return (
    <li className="rounded-xl border border-border bg-surface p-3 sm:p-4" data-testid={`action-${action.key ?? action.id}`}>
      <div className="flex flex-wrap items-start gap-x-4 gap-y-3">
        <div className="flex min-w-0 flex-1 basis-60 items-start gap-3">
          <span className="w-9 shrink-0 pt-0.5 text-right text-xs text-muted tabular-nums">
            <span className="sr-only">Order: </span>
            {order}
          </span>
          <ActionIcon action={action} className="mt-0.5 size-5 shrink-0 text-accent" />
          <div className="min-w-0">
            <p className="flex flex-wrap items-center gap-x-2 gap-y-1 text-sm font-medium text-text">
              {action.label}
              {action.locked ? (
                <Badge>
                  <Lock aria-hidden className="size-3" />
                  Locked
                </Badge>
              ) : null}
              {action.draft ? <Badge tone="warn">Draft</Badge> : null}
            </p>
            <p className="mt-0.5 text-xs text-muted">
              <span className="sr-only">Skill: </span>
              {action.skill ? <code className="font-mono">{action.skill}</code> : action.kind === "builtin" ? "Built in, no skill" : "No skill yet"}
            </p>
            <p className="mt-0.5 text-xs text-muted">
              <span className="sr-only">Shows in: </span>
              {whereText(action.visibility)}
            </p>
          </div>
        </div>
        <div className="flex flex-wrap items-center gap-2">
          {action.draft ? (
            canPublish ? (
              <Button size="sm" variant="primary" loading={update.isPending} aria-label={`Publish ${action.label}`} onClick={() => void publish()}>
                <Rocket aria-hidden className="size-3.5" />
                Publish
              </Button>
            ) : (
              <UnavailableButton size="sm" variant="primary" reason="Pick a skill first: edit this draft to choose one." aria-label={`Publish ${action.label}`}>
                <Rocket aria-hidden className="size-3.5" />
                Publish
              </UnavailableButton>
            )
          ) : null}
          {editButton}
          {deleteButton}
        </div>
      </div>
    </li>
  );
}
