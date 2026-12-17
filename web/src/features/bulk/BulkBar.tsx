import { Archive, ChevronDown, CircleAlert, CheckCheck, FolderInput, Tag, Tags, Trash2, X } from "lucide-react";
import { useMemo, useRef, useState, type FormEvent } from "react";
import type { Label, ThreadResult } from "@/api/models";
import { ApiError } from "@/api/client";
import {
  errorMessage,
  resultToast,
  summarizeResults,
  useArchive,
  useChangeLabels,
  useConfirmClassification,
  useCreateLabel,
  useMoveThreads,
  useRunAction,
  useTrash,
} from "@/api/mutations";
import { iconForAction } from "@/components/ui/action-icons";
import { Button } from "@/components/ui/button";
import { ConfirmDialog, Dialog } from "@/components/ui/dialog";
import { Input } from "@/components/ui/input";
import { Menu, MenuContent, MenuItem, MenuSeparator, MenuTrigger } from "@/components/ui/menu";
import { Spinner } from "@/components/ui/spinner";
import { useToast } from "@/components/ui/toast";
import { runStartedToast } from "@/features/inbox/commands";
import type { BulkBarProps } from "@/features/inbox/slots";
import { aiPrefixOf, allInAiSections, bulkActions, confirmItems, newLabelProblem } from "./selection-rules";

const CLAUDE_OFF = "Claude is not connected";
const byName = (a: Label, b: Label) => a.name.localeCompare(b.name, undefined, { sensitivity: "base" });
const plural = (n: number, word: string) => `${n} ${word}${n === 1 ? "" : "s"}`;

interface Failure {
  threadId: string;
  error: string;
}

interface Report {
  attempted: number;
  failures: Failure[];
}

/**
 * The bar over the checked rows (guide 9.4). Every button is one click and one request, and every
 * control is off while a request runs. After a bulk write, the threads that failed stay checked
 * and are listed with the server's reason; the ones that worked are unchecked.
 */
export function BulkBar({ items, sections, labels, actions, threads, runnerReady, onClear, onRetain }: BulkBarProps) {
  const { toast } = useToast();
  const move = useMoveThreads();
  const changeLabels = useChangeLabels();
  const confirm = useConfirmClassification();
  const archive = useArchive();
  const trash = useTrash();
  const runAction = useRunAction();
  const createLabel = useCreateLabel();

  const guard = useRef(false);
  const [working, setWorking] = useState(false);
  const [report, setReport] = useState<Report | null>(null);
  const [problem, setProblem] = useState<string | null>(null);
  const [askDelete, setAskDelete] = useState(false);
  const [newLabelOpen, setNewLabelOpen] = useState(false);

  const sectionByKey = useMemo(() => new Map(sections.map((section) => [section.key, section])), [sections]);
  const ids = useMemo(() => [...new Set(items.map((item) => item.threadId))], [items]);
  const count = ids.length;
  const showConfirm = allInAiSections(items, sectionByKey);
  const skillActions = useMemo(() => bulkActions(items, sectionByKey, actions), [items, sectionByKey, actions]);

  const groupLabels = useMemo(() => labels.filter((label) => label.groupable && !label.is_ai).sort(byName), [labels]);
  const addableLabels = useMemo(() => labels.filter((label) => !label.is_ai).sort(byName), [labels]);
  const removable = useMemo(() => {
    const counts = new Map<string, number>();
    for (const id of ids) for (const labelId of new Set(threads[id]?.label_ids ?? [])) counts.set(labelId, (counts.get(labelId) ?? 0) + 1);
    return labels.filter((label) => !label.is_ai && counts.has(label.id)).sort(byName).map((label) => ({ label, on: counts.get(label.id) ?? 0 }));
  }, [labels, ids, threads]);

  const subjectOf = (id: string) => threads[id]?.subject.trim() || "(no subject)";

  /** Run one bulk write. The guard makes a second click in the same moment do nothing. */
  const perform = async (
    write: () => Promise<{ results: ThreadResult[] }>,
    verb: string,
    okTitle?: (emails: number) => string,
  ): Promise<boolean> => {
    if (guard.current) return false;
    guard.current = true;
    setWorking(true);
    setReport(null);
    setProblem(null);
    try {
      const { results } = await write();
      const failed = results.filter((result) => result.status === "failed");
      toast(okTitle && failed.length === 0 ? { title: okTitle(results.length), tone: "ok" } : resultToast(results, verb));
      if (failed.length === 0) {
        onClear();
        return true;
      }
      onRetain(summarizeResults(results).failedIds);
      setReport({ attempted: results.length, failures: failed.map((result) => ({ threadId: result.thread_id, error: result.error ?? "Failed" })) });
      return false;
    } catch (error) {
      // The mutation already showed a toast. Keep the selection so the owner can try again.
      setProblem(errorMessage(error));
      return false;
    } finally {
      guard.current = false;
      setWorking(false);
    }
  };

  const doMove = (label: Label) => perform(() => move.mutateAsync({ thread_ids: ids, label_id: label.id }), "Moved", (n) => `Moved ${plural(n, "email")} to ${label.name}`);
  const doAdd = (label: Label) =>
    perform(
      () => changeLabels.mutateAsync({ thread_ids: ids, add: [label.id], remove: [] }),
      "Labeled",
      (n) => `Added ${label.name} to ${plural(n, "email")}`,
    );
  const doRemove = (label: Label) =>
    perform(
      () => changeLabels.mutateAsync({ thread_ids: ids, add: [], remove: [label.id] }),
      "Changed labels on",
      (n) => `Removed ${label.name} from ${plural(n, "email")}`,
    );
  const doConfirm = () => perform(() => confirm.mutateAsync({ items: confirmItems(items, sectionByKey) }), "Confirmed");
  const doArchive = () => perform(() => archive.mutateAsync({ thread_ids: ids }), "Archived");
  const doTrash = () => perform(() => trash.mutateAsync({ thread_ids: ids }), "Moved to trash");

  const doRun = async (actionId: string, label: string) => {
    if (guard.current) return;
    guard.current = true;
    setWorking(true);
    setReport(null);
    setProblem(null);
    try {
      const sectionKey = items[0]?.sectionKey ?? "";
      const data = await runAction.mutateAsync({ action_id: actionId, thread_ids: ids, section_key: sectionKey });
      toast(runStartedToast(label, data));
      onClear();
    } catch (error) {
      setProblem(errorMessage(error));
    } finally {
      guard.current = false;
      setWorking(false);
    }
  };

  const stillChecked = new Set(ids);
  const shownFailures = report?.failures.filter((failure) => stillChecked.has(failure.threadId)) ?? [];

  return (
    <div
      role="region"
      aria-label="Bulk actions"
      aria-busy={working || undefined}
      className="animate-rise rounded-2xl border border-border-strong bg-surface-2/95 p-2 shadow-pop backdrop-blur"
    >
      {shownFailures.length > 0 && report ? (
        <div role="alert" className="mb-2 rounded-xl border border-danger/30 bg-danger/10 px-3 py-2 text-sm">
          <p className="flex items-center gap-2 font-medium text-text">
            <CircleAlert aria-hidden className="size-4 shrink-0 text-danger" />
            {`${shownFailures.length} of ${report.attempted} could not be changed. They stay checked.`}
          </p>
          <ul className="mt-1.5 max-h-32 list-none space-y-0.5 overflow-y-auto p-0 text-xs text-muted">
            {shownFailures.map((failure) => (
              <li key={failure.threadId} className="break-words">
                <span className="text-text">{subjectOf(failure.threadId)}</span>: {failure.error}
              </li>
            ))}
          </ul>
        </div>
      ) : null}
      {problem ? (
        <p role="alert" className="mb-2 flex items-center gap-2 rounded-xl border border-danger/30 bg-danger/10 px-3 py-2 text-sm text-text">
          <CircleAlert aria-hidden className="size-4 shrink-0 text-danger" />
          {problem} Nothing was changed; your selection is kept.
        </p>
      ) : null}

      <div className="flex flex-wrap items-center gap-1.5">
        <p aria-live="polite" className="flex items-center gap-2 px-2 text-sm font-medium text-text tabular-nums">
          {`${count} selected`}
          {working ? (
            <>
              <Spinner />
              <span className="sr-only">Working</span>
            </>
          ) : null}
        </p>

        <Menu>
          <MenuTrigger asChild>
            <Button size="sm" disabled={working}>
              <FolderInput aria-hidden className="size-3.5" />
              Move to group
              <ChevronDown aria-hidden className="size-3.5" />
            </Button>
          </MenuTrigger>
          <MenuContent className="max-h-72 overflow-y-auto">
            {groupLabels.length === 0 ? <MenuItem disabled>No groups yet</MenuItem> : null}
            {groupLabels.map((label) => (
              <MenuItem key={label.id} onSelect={() => void doMove(label)}>
                {label.name}
              </MenuItem>
            ))}
          </MenuContent>
        </Menu>

        <Menu>
          <MenuTrigger asChild>
            <Button size="sm" disabled={working}>
              <Tag aria-hidden className="size-3.5" />
              Add label
              <ChevronDown aria-hidden className="size-3.5" />
            </Button>
          </MenuTrigger>
          <MenuContent className="max-h-72 overflow-y-auto">
            {addableLabels.map((label) => (
              <MenuItem key={label.id} onSelect={() => void doAdd(label)}>
                {label.name}
              </MenuItem>
            ))}
            {addableLabels.length > 0 ? <MenuSeparator /> : null}
            <MenuItem onSelect={() => setNewLabelOpen(true)}>Create new label&hellip;</MenuItem>
          </MenuContent>
        </Menu>

        <Menu>
          <MenuTrigger asChild>
            <Button size="sm" disabled={working}>
              <Tags aria-hidden className="size-3.5" />
              Remove label
              <ChevronDown aria-hidden className="size-3.5" />
            </Button>
          </MenuTrigger>
          <MenuContent className="max-h-72 overflow-y-auto">
            {removable.length === 0 ? <MenuItem disabled>No labels to remove</MenuItem> : null}
            {removable.map(({ label, on }) => (
              <MenuItem key={label.id} hint={on === count ? undefined : `on ${on} of ${count}`} onSelect={() => void doRemove(label)}>
                {label.name}
              </MenuItem>
            ))}
          </MenuContent>
        </Menu>

        {showConfirm ? (
          <Button size="sm" variant="primary" disabled={working} onClick={() => void doConfirm()}>
            <CheckCheck aria-hidden className="size-3.5" />
            Confirm classification
          </Button>
        ) : null}

        {skillActions.length > 0 ? (
          <Menu>
            <MenuTrigger asChild>
              <Button size="sm" disabled={working}>
                Actions
                <ChevronDown aria-hidden className="size-3.5" />
              </Button>
            </MenuTrigger>
            <MenuContent className="max-h-72 overflow-y-auto">
              {skillActions.map((action) => (
                <MenuItem
                  key={action.id}
                  icon={iconForAction(action)}
                  disabled={!runnerReady}
                  hint={runnerReady ? undefined : CLAUDE_OFF}
                  onSelect={() => void doRun(action.id, action.label)}
                >
                  {action.label}
                </MenuItem>
              ))}
            </MenuContent>
          </Menu>
        ) : null}

        <Button size="sm" disabled={working} onClick={() => void doArchive()}>
          <Archive aria-hidden className="size-3.5" />
          Archive
        </Button>
        <Button size="sm" variant="danger" disabled={working} onClick={() => setAskDelete(true)}>
          <Trash2 aria-hidden className="size-3.5" />
          Delete
        </Button>
        <Button size="sm" variant="ghost" disabled={working} className="ml-auto" onClick={onClear}>
          <X aria-hidden className="size-3.5" />
          Clear
        </Button>
      </div>

      <ConfirmDialog
        open={askDelete}
        onOpenChange={setAskDelete}
        title={`Delete ${plural(count, "email")}?`}
        description="They move to Gmail's trash, where they stay for 30 days."
        confirmLabel="Delete"
        onConfirm={() => void doTrash()}
      />
      <NewLabelDialog
        open={newLabelOpen}
        onOpenChange={setNewLabelOpen}
        labels={labels}
        busy={working || createLabel.isPending}
        onCreate={async (name) => {
          const created = await createLabel.mutateAsync({ name });
          setNewLabelOpen(false);
          await doAdd(created);
        }}
      />
    </div>
  );
}

interface NewLabelDialogProps {
  open: boolean;
  onOpenChange: (open: boolean) => void;
  labels: readonly Label[];
  busy: boolean;
  /** Creates the label and adds it. Throws when the server refuses. */
  onCreate: (name: string) => Promise<void>;
}

/** "Create new label": checks the name in the browser (guide 9.5); the server's answer is final. */
function NewLabelDialog({ open, onOpenChange, labels, busy, onCreate }: NewLabelDialogProps) {
  const [name, setName] = useState("");
  const [problem, setProblem] = useState<string | null>(null);
  const [creating, setCreating] = useState(false);
  const prefix = aiPrefixOf(labels);

  const submit = async (event: FormEvent) => {
    event.preventDefault();
    if (creating) return;
    const bad = newLabelProblem(name, labels);
    setProblem(bad);
    if (bad) return;
    setCreating(true);
    try {
      await onCreate(name.trim());
      setName("");
    } catch (error) {
      setProblem(error instanceof ApiError && error.code === "label_exists" ? "A label with that name already exists." : errorMessage(error));
    } finally {
      setCreating(false);
    }
  };

  return (
    <Dialog
      open={open}
      onOpenChange={(next) => {
        if (!next) setProblem(null);
        onOpenChange(next);
      }}
      title="Create new label"
      description="The label is created in Gmail and added to the checked emails."
    >
      <form onSubmit={(event) => void submit(event)} noValidate>
        <label htmlFor="bulk-new-label" className="mb-1 block text-xs font-medium text-muted">
          Label name
        </label>
        <Input
          id="bulk-new-label"
          value={name}
          maxLength={100}
          autoComplete="off"
          disabled={creating || busy}
          aria-invalid={problem ? true : undefined}
          aria-describedby="bulk-new-label-help"
          onChange={(event) => {
            setName(event.target.value);
            setProblem(null);
          }}
        />
        <p id="bulk-new-label-help" role={problem ? "alert" : undefined} className={problem ? "mt-1 text-xs text-danger" : "mt-1 text-xs text-muted"}>
          {problem ?? `1 to 100 characters, not starting with ${prefix}.`}
        </p>
        <div className="mt-4 flex justify-end gap-2">
          <Button variant="ghost" onClick={() => onOpenChange(false)} disabled={creating}>
            Cancel
          </Button>
          <Button type="submit" variant="primary" loading={creating} disabled={busy}>
            Create and add
          </Button>
        </div>
      </form>
    </Dialog>
  );
}
