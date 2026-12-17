import { Pencil, Trash2 } from "lucide-react";
import { useId, useState, type FormEvent } from "react";
import { useLabels, useSettings } from "@/api/hooks";
import type { Label } from "@/api/models";
import { useCreateLabel, useDeleteLabel, useRenameLabel } from "@/api/mutations";
import { Button } from "@/components/ui/button";
import { ConfirmDialog, Dialog } from "@/components/ui/dialog";
import { IconButton } from "@/components/ui/icon-button";
import { Input } from "@/components/ui/input";
import { useToast } from "@/components/ui/toast";
import { Gate } from "./parts";
import { labelNameProblem } from "./reorder";

/** Create, rename and delete Gmail labels (guide 9.5). The classifier's ?labels are not listed. */
export function LabelManager() {
  const labels = useLabels();
  return (
    <Gate query={labels} what="the labels">
      {(all) => <LabelList labels={all.filter((label) => !label.is_ai)} allNames={all.map((label) => label.name)} />}
    </Gate>
  );
}

function LabelList({ labels, allNames }: { labels: Label[]; allNames: string[] }) {
  const settings = useSettings();
  const aiPrefix = settings.data?.ai_prefix ?? "?";
  const create = useCreateLabel();
  const rename = useRenameLabel();
  const remove = useDeleteLabel();
  const { toast } = useToast();
  const [draft, setDraft] = useState("");
  const [problem, setProblem] = useState<string | null>(null);
  const [renaming, setRenaming] = useState<Label | null>(null);
  const [deleting, setDeleting] = useState<Label | null>(null);
  const inputId = useId();

  const add = async (event: FormEvent) => {
    event.preventDefault();
    const found = labelNameProblem(draft, allNames, aiPrefix);
    setProblem(found);
    if (found) return;
    try {
      const label = await create.mutateAsync({ name: draft.trim() });
      toast({ title: `Created label ${label.name}`, tone: "ok" });
      setDraft("");
    } catch {
      // The toast already says why.
    }
  };

  return (
    <div>
      {labels.length === 0 ? (
        <p className="mb-3 text-sm text-muted">No labels yet. Create one below.</p>
      ) : (
        <ul aria-label="Labels" className="mb-3 divide-y divide-border rounded-xl border border-border">
          {labels.map((label) => (
            <li key={label.id} className="flex items-center gap-2 px-3 py-1.5">
              <span className="min-w-0 flex-1 truncate font-mono text-sm">{label.name}</span>
              <IconButton icon={Pencil} label={`Rename ${label.name}`} onClick={() => setRenaming(label)} />
              <IconButton icon={Trash2} label={`Delete ${label.name}`} onClick={() => setDeleting(label)} />
            </li>
          ))}
        </ul>
      )}

      <form onSubmit={(event) => void add(event)} className="flex gap-2">
        <label htmlFor={inputId} className="sr-only">
          New label name
        </label>
        <Input
          id={inputId}
          value={draft}
          onChange={(event) => setDraft(event.target.value)}
          placeholder="New label name"
          aria-invalid={problem ? true : undefined}
          className="max-w-xs"
        />
        <Button type="submit" loading={create.isPending}>
          Create label
        </Button>
      </form>
      {problem ? (
        <p role="alert" className="mt-1.5 text-sm text-danger">
          {problem}
        </p>
      ) : null}

      {renaming ? (
        <RenameDialog
          label={renaming}
          names={allNames}
          aiPrefix={aiPrefix}
          saving={rename.isPending}
          onClose={() => setRenaming(null)}
          onSave={async (name) => {
            try {
              await rename.mutateAsync({ id: renaming.id, name });
              toast({ title: `Renamed to ${name}`, tone: "ok" });
              setRenaming(null);
            } catch {
              // The toast already says why; the dialog stays open.
            }
          }}
        />
      ) : null}

      <ConfirmDialog
        open={deleting !== null}
        onOpenChange={(open) => !open && setDeleting(null)}
        title={`Delete the label ${deleting?.name ?? ""}?`}
        description="Gmail removes this label from every email that has it. The emails themselves stay. This can't be undone."
        confirmLabel="Delete label"
        onConfirm={() => {
          const target = deleting;
          if (!target) return;
          remove.mutateAsync({ id: target.id }).then(
            () => toast({ title: `Deleted label ${target.name}`, tone: "ok" }),
            () => undefined,
          );
        }}
      />
    </div>
  );
}

function RenameDialog({
  label,
  names,
  aiPrefix,
  saving,
  onClose,
  onSave,
}: {
  label: Label;
  names: string[];
  aiPrefix: string;
  saving: boolean;
  onClose: () => void;
  onSave: (name: string) => Promise<void>;
}) {
  const [name, setName] = useState(label.name);
  const [problem, setProblem] = useState<string | null>(null);
  const inputId = useId();

  const submit = (event: FormEvent) => {
    event.preventDefault();
    const found = labelNameProblem(name, names, aiPrefix, label.name);
    setProblem(found);
    if (!found) void onSave(name.trim());
  };

  return (
    <Dialog open onOpenChange={(open) => !open && onClose()} title={`Rename ${label.name}`} description="Gmail renames it on every email that has it.">
      <form onSubmit={submit} className="space-y-3">
        <div>
          <label htmlFor={inputId} className="mb-1 block text-sm font-medium">
            New name
          </label>
          <Input id={inputId} value={name} onChange={(event) => setName(event.target.value)} aria-invalid={problem ? true : undefined} />
          {problem ? (
            <p role="alert" className="mt-1.5 text-sm text-danger">
              {problem}
            </p>
          ) : null}
        </div>
        <div className="flex justify-end gap-2">
          <Button variant="ghost" onClick={onClose}>
            Cancel
          </Button>
          <Button type="submit" variant="primary" loading={saving}>
            Rename
          </Button>
        </div>
      </form>
    </Dialog>
  );
}
