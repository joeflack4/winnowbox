import { useQueryClient } from "@tanstack/react-query";
import { useId, useState, type SyntheticEvent } from "react";
import { flushSync } from "react-dom";
import { ChevronRight } from "lucide-react";
import { isRunnerReady, useClassification, useLabels, useSession, useSettings, useStatus } from "@/api/hooks";
import { queryKeys } from "@/api/keys";
import { useCreateLabel } from "@/api/mutations";
import type { Classification } from "@/api/models";
import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import { ConfirmDialog } from "@/components/ui/dialog";
import { Input, Textarea } from "@/components/ui/input";
import { useToast } from "@/components/ui/toast";
import { useMarkSynced, useSaveClassification, useSendToClaude } from "@/features/settings/hooks";
import { Card, Gate, ListSkeleton, PageHeader } from "@/features/settings/parts";
import { RunProgress } from "@/features/settings/RunProgress";
import { labelNameProblem, mergeOrder } from "@/features/settings/reorder";
import { Switch } from "@/features/settings/Switch";
import { NavigationGuard } from "./NavigationGuard";
import { EMPTY_CATEGORY, baseLabelNames, categoryNames, draftFrom, problemsIn, toInput, type CategoryDraft, type RulesDraft } from "./rules";
import { useBottomBar } from "@/features/help/useBottomBar";

/** Classification rules: what each label means, two switches, and the account skill's status. */
export function ClassificationPage() {
  const classification = useClassification();
  const labels = useLabels();
  const settings = useSettings();
  return (
    <div className="pb-10">
      <PageHeader
        title="Classification"
        intro="Tell the classifier what each of your labels means. Saved rules apply from the next classify run. Emails already sorted are not touched."
      />
      <Gate query={classification} what="the rules" rows={5}>
        {(data) =>
          labels.isPending ? (
            <ListSkeleton rows={4} />
          ) : (
            <RulesForm
              // A fresh form whenever the rules come from a different version than the one being edited.
              key={data.version}
              data={data}
              labelNames={mergeOrder(settings.data?.label_order ?? [], baseLabelNames(labels.data ?? []))}
              labelsFailed={labels.isError}
              allLabelNames={(labels.data ?? []).map((label) => label.name)}
            />
          )
        }
      </Gate>
    </div>
  );
}

function RulesForm({ data, labelNames, labelsFailed, allLabelNames }: { data: Classification; labelNames: string[]; labelsFailed: boolean; allLabelNames: string[] }) {
  const names = categoryNames(labelNames, data.categories);
  // Saved categories for labels that are not active for classification (not groups, or gone) are kept, but tucked
  // away below the active ones. If the labels could not be loaded, nothing is known to be hidden.
  const hiddenNames = labelsFailed ? [] : names.filter((name) => !labelNames.includes(name));
  const activeNames = names.filter((name) => !hiddenNames.includes(name));
  const [showHidden, setShowHidden] = useState(false);
  const hiddenId = useId();
  const [draft, setDraft] = useState<RulesDraft>(() => draftFrom(data));
  const [tried, setTried] = useState(false);
  // One category open at a time, so the list stays easy to scan. Every editor stays mounted, only hidden.
  const [openName, setOpenName] = useState<string | null>(null);
  const toggle = (name: string) => setOpenName((current) => (current === name ? null : name));
  const save = useSaveClassification();
  const bottomBar = useBottomBar();
  // Keeping the Claude skill in step is the owner's job alone.
  const owner = useSession().data?.user.is_owner ?? true;
  const { toast } = useToast();
  const generalId = useId();
  const archiveId = useId();
  const newLabelsId = useId();

  const input = toInput(draft, names);
  const dirty = JSON.stringify(input) !== JSON.stringify(toInput(draftFrom(data), names));
  const problems = problemsIn(input);

  const setCategory = (label: string, patch: Partial<CategoryDraft>) =>
    setDraft((all) => ({ ...all, categories: { ...all.categories, [label]: { ...(all.categories[label] ?? EMPTY_CATEGORY), ...patch } } }));

  const submit = async () => {
    setTried(true);
    if (problems.length > 0) return;
    try {
      const saved = await save.mutateAsync(input);
      setTried(false);
      setDraft(draftFrom(saved));
      toast({ title: `Rules saved as version ${saved.version}`, description: "They apply from the next classify run.", tone: "ok" });
    } catch {
      // The toast already says why; what was typed stays.
    }
  };

  return (
    <form
      onSubmit={(event) => {
        event.preventDefault();
        void submit();
      }}
      className="space-y-5"
    >
      <NavigationGuard when={dirty} />

      <Card id="general-heading" title="General instructions" intro="Anything that applies to every email, in your own words.">
        <label htmlFor={generalId} className="sr-only">
          General instructions
        </label>
        <Textarea id={generalId} value={draft.general} maxLength={8000} onChange={(event) => setDraft({ ...draft, general: event.target.value })} className="min-h-32" />
      </Card>

      <Card
        id="categories-heading"
        title="Categories"
        intro="One for each label. Describe what belongs in it. Keywords and examples help the classifier choose. Leave a category empty if it needs no hints."
      >
        {labelsFailed ? (
          <p role="alert" className="mb-3 text-sm text-danger">
            Couldn&rsquo;t load your labels, so only categories you already saved are shown.
          </p>
        ) : null}
        <LabelHelp
          names={names}
          undescribed={activeNames.filter((name) => !(draft.categories[name]?.description ?? "").trim())}
          existing={allLabelNames}
          onJump={(name) => {
            // The box must be shown before it can take focus.
            flushSync(() => setOpenName(name));
            const box = document.getElementById(descriptionId(names.indexOf(name)));
            box?.scrollIntoView({ block: "center" });
            box?.focus();
          }}
        />
        {activeNames.length > 0 ? (
          <ul aria-label="Categories" className="mt-3 space-y-2">
            {activeNames.map((name) => (
              <CategoryEditor
                key={name}
                name={name}
                descriptionId={descriptionId(names.indexOf(name))}
                open={openName === name}
                onToggle={() => toggle(name)}
                value={draft.categories[name] ?? EMPTY_CATEGORY}
                onChange={(patch) => setCategory(name, patch)}
              />
            ))}
          </ul>
        ) : null}
        {hiddenNames.length > 0 ? (
          <section aria-label="Hidden groups" className="mt-4 rounded-xl border border-border bg-surface-2/50 p-3">
            <p className="text-sm text-muted">
              {hiddenNames.length === 1 ? "1 group is" : `${hiddenNames.length} groups are`} hidden because{" "}
              {hiddenNames.length === 1 ? "its label is" : "their labels are"} not active for classification.{" "}
              <button
                type="button"
                aria-expanded={showHidden}
                aria-controls={hiddenId}
                onClick={() => setShowHidden(!showHidden)}
                className="font-medium text-accent underline underline-offset-2 hover:text-accent-strong"
              >
                {showHidden ? "Hide the list" : "Click to see the full list"}
              </button>
            </p>
            {showHidden ? (
              <ul id={hiddenId} aria-label="Hidden categories" className="mt-3 space-y-2">
                {hiddenNames.map((name) => (
                  <CategoryEditor
                    key={name}
                    name={name}
                    descriptionId={descriptionId(names.indexOf(name))}
                    open={openName === name}
                    onToggle={() => toggle(name)}
                    value={draft.categories[name] ?? EMPTY_CATEGORY}
                    onChange={(patch) => setCategory(name, patch)}
                  />
                ))}
              </ul>
            ) : null}
          </section>
        ) : null}
      </Card>

      <Card id="switches-heading" title="Options">
        <div className="space-y-4">
          <div className="flex items-start gap-3">
            <Switch checked={draft.archiveDone} onCheckedChange={(checked) => setDraft({ ...draft, archiveDone: checked })} labelledBy={archiveId} />
            <p id={archiveId} className="pt-0.5 text-sm">
              Archive when the latest message is only &lsquo;done&rsquo;.
            </p>
          </div>
          <div className="flex items-start gap-3">
            <Switch checked={draft.allowNewLabels} onCheckedChange={(checked) => setDraft({ ...draft, allowNewLabels: checked })} labelledBy={newLabelsId} />
            <p id={newLabelsId} className="pt-0.5 text-sm">
              Allow the classifier to suggest a label that does not exist yet.
            </p>
          </div>
        </div>
      </Card>

      <div ref={bottomBar} className="sticky bottom-0 z-10 -mx-1 flex flex-wrap items-center gap-3 rounded-xl border border-border bg-surface/95 px-4 py-3 backdrop-blur">
        <Button type="submit" variant="primary" loading={save.isPending} disabled={!dirty}>
          Save rules
        </Button>
        <Button
          disabled={!dirty || save.isPending}
          onClick={() => {
            setDraft(draftFrom(data));
            setTried(false);
          }}
        >
          Discard changes
        </Button>
        <p role="status" className="text-sm text-muted">
          {dirty ? "You have unsaved changes." : `Saved. Version ${data.version}.`}
        </p>
        {tried && problems.length > 0 ? (
          <ul role="alert" className="basis-full text-sm text-danger">
            {problems.map((problem) => (
              <li key={problem}>{problem}</li>
            ))}
          </ul>
        ) : null}
      </div>

      <Preview text={data.preview} dirty={dirty} />
      {owner ? <SkillStatus data={data} dirty={dirty} /> : null}
    </form>
  );
}

interface CategoryEditorProps {
  name: string;
  descriptionId: string;
  value: CategoryDraft;
  open: boolean;
  onToggle: () => void;
  onChange: (patch: Partial<CategoryDraft>) => void;
}

/** One row of the accordion: a button with the label and a summary, and the label's fields under it when open. */
function CategoryEditor({ name, descriptionId: textId, value, open, onToggle, onChange }: CategoryEditorProps) {
  const base = useId();
  return (
    <li className="rounded-xl border border-border bg-surface-2">
      <h3>
        <button
          type="button"
          aria-expanded={open}
          aria-controls={`${base}-panel`}
          onClick={onToggle}
          className="flex w-full items-center gap-2 rounded-xl px-3 py-2.5 text-left hover:bg-surface"
        >
          <ChevronRight aria-hidden className={`size-4 shrink-0 text-muted transition-transform ${open ? "rotate-90" : ""}`} />
          <span className="max-w-[55%] shrink-0 truncate font-mono text-sm text-text">
            {name}
          </span>{" "}
          <span className="min-w-0 flex-1 truncate text-right text-xs text-muted">
            {summaryOf(value)}
          </span>
        </button>
      </h3>
      <div id={`${base}-panel`} hidden={!open} className="px-3 pb-3">
        <fieldset className="space-y-2.5">
          <legend className="sr-only">{name}</legend>
          <div>
            <label htmlFor={textId} className="mb-1 block text-xs font-medium text-muted">
              Description
            </label>
            <Textarea id={textId} value={value.description} maxLength={1000} onChange={(event) => onChange({ description: event.target.value })} className="min-h-16" />
          </div>
          <div>
            <label htmlFor={`${base}-k`} className="mb-1 block text-xs font-medium text-muted">
              Keywords (separate with commas)
            </label>
            <Input id={`${base}-k`} value={value.keywords} onChange={(event) => onChange({ keywords: event.target.value })} />
          </div>
          <div>
            <label htmlFor={`${base}-e`} className="mb-1 block text-xs font-medium text-muted">
              Examples (one per line)
            </label>
            <Textarea id={`${base}-e`} value={value.examples} onChange={(event) => onChange({ examples: event.target.value })} className="min-h-16" />
          </div>
        </fieldset>
      </div>
    </li>
  );
}

/** What a closed row says: the start of the description, then how many keywords and examples there are. */
function summaryOf(value: CategoryDraft): string {
  const [entry] = toInput({ general: "", archiveDone: false, allowNewLabels: false, categories: { x: value } }, ["x"]).categories;
  if (!entry) return "No details yet";
  const count = (n: number, word: string) => (n ? `${n} ${word}${n === 1 ? "" : "s"}` : "");
  return [entry.description || "No description", count(entry.keywords.length, "keyword"), count(entry.examples.length, "example")].filter(Boolean).join(" · ");
}

function Preview({ text, dirty }: { text: string; dirty: boolean }) {
  return (
    <Card
      id="preview-heading"
      title="Preview"
      intro={`The rules text sent with every classify run, made by the server from the saved rules.${dirty ? " Save your changes to update it." : ""}`}
    >
      {text.trim() ? (
        // A scrollable region must be reachable by keyboard so it can be read with the arrow keys.
        // eslint-disable-next-line jsx-a11y/no-noninteractive-tabindex
        <pre tabIndex={0} className="max-h-80 overflow-auto rounded-xl border border-border bg-bg p-3 font-mono text-xs leading-relaxed whitespace-pre-wrap text-muted">
          {text}
        </pre>
      ) : (
        <p className="text-sm text-muted">Nothing yet. Write some rules above and save.</p>
      )}
    </Card>
  );
}

function SkillStatus({ data, dirty }: { data: Classification; dirty: boolean }) {
  const status = useStatus();
  const send = useSendToClaude();
  const mark = useMarkSynced();
  const { toast } = useToast();
  const [runId, setRunId] = useState<string | null>(null);
  const [confirming, setConfirming] = useState(false);
  const reasonId = useId();
  const markReasonId = useId();
  const inSync = data.skill_synced_version === data.version;
  const ready = isRunnerReady(status.data);
  const sendReason = !ready
    ? "Claude isn't connected, so the rules can't be sent."
    : dirty
      ? "Save your changes first. Only saved rules are sent."
      : null;
  const markReason = inSync ? "The account skill is already marked as matching these rules." : dirty ? "Save your changes first." : null;

  return (
    <Card id="skill-heading" title="Account skill">
      <div className="flex flex-wrap items-center gap-2 text-sm">
        <span>Rules version {data.version}.</span>
        <span>{data.skill_synced_version > 0 ? `The account skill matches version ${data.skill_synced_version}.` : "The account skill has never been marked as matching."}</span>
        <Badge tone={inSync ? "ok" : "warn"}>{inSync ? "In sync" : "Out of date"}</Badge>
      </div>
      <p className="mt-2 max-w-prose text-sm text-muted">
        Saved rules apply from the next classify run, because every run carries them. The skill on your Claude account is different: it changes only when you accept
        the emailed text on a card. Send to Claude emails you that text; once you have accepted it, mark the skill as synced.
      </p>
      <div className="mt-3 flex flex-wrap items-center gap-2">
        <Button
          loading={send.isPending}
          aria-disabled={sendReason ? true : undefined}
          aria-describedby={sendReason ? reasonId : undefined}
          onClick={() => {
            if (sendReason) return;
            send.mutateAsync().then(
              (run) => setRunId(run.id),
              () => undefined,
            );
          }}
        >
          Send to Claude
        </Button>
        <Button
          loading={mark.isPending}
          aria-disabled={markReason ? true : undefined}
          aria-describedby={markReason ? markReasonId : undefined}
          onClick={() => !markReason && setConfirming(true)}
        >
          Mark as synced
        </Button>
      </div>
      {sendReason ? (
        <p id={reasonId} className="mt-2 text-xs text-muted">
          Send to Claude: {sendReason}
        </p>
      ) : null}
      {markReason ? (
        <p id={markReasonId} className="mt-1 text-xs text-muted">
          Mark as synced: {markReason}
        </p>
      ) : null}
      {runId ? (
        <div className="mt-3">
          <RunProgress runId={runId} label="Sending the rules to Claude" />
          <p className="mt-1 text-xs text-muted">When it finishes, look for the email from Claude with the proposed skill text.</p>
        </div>
      ) : null}
      <ConfirmDialog
        open={confirming}
        onOpenChange={setConfirming}
        title="Mark the account skill as synced?"
        description={`Only do this after you accepted the emailed text on its card. It records that the skill matches rules version ${data.version}.`}
        confirmLabel="Mark as synced"
        tone="primary"
        onConfirm={() => {
          mark.mutateAsync().then(
            () => toast({ title: "Marked as synced", tone: "ok" }),
            () => undefined,
          );
        }}
      />
    </Card>
  );
}

const descriptionId = (index: number) => `category-${index}-description`;

/**
 * Help above the categories: what to do about labels that have no description yet (each with an "Add details"
 * button that jumps to its box), and a way to create a label without leaving the page.
 */
function LabelHelp({ names, undescribed, existing, onJump }: { names: string[]; undescribed: string[]; existing: string[]; onJump: (name: string) => void }) {
  const settings = useSettings();
  const aiPrefix = settings.data?.ai_prefix ?? "?";
  const create = useCreateLabel();
  const client = useQueryClient();
  const { toast } = useToast();
  const [draft, setDraft] = useState("");
  const [problem, setProblem] = useState<string | null>(null);
  const inputId = useId();

  const add = async (event: SyntheticEvent) => {
    event.preventDefault();
    const found = labelNameProblem(draft, existing, aiPrefix);
    setProblem(found);
    if (found) return;
    try {
      const label = await create.mutateAsync({ name: draft.trim() });
      toast({ title: `Created label ${label.name}`, description: "Claude can choose it from the next classify run.", tone: "ok" });
      setDraft("");
      void client.invalidateQueries({ queryKey: queryKeys.classification });
    } catch {
      // The toast already says why.
    }
  };

  return (
    <div className="space-y-3">
      {names.length === 0 ? (
        <p className="text-sm text-muted">
          You have no labels yet. Claude can only choose from your own labels, so create one below and classify again.
        </p>
      ) : undescribed.length > 0 ? (
        <section aria-label="Labels without a description" className="rounded-xl border border-info/30 bg-info/10 p-3 text-sm">
          <p>
            Claude can only choose from your own labels, and until you describe a label it judges it by its name alone. Add a few
            words about what belongs in each one so it picks well.
          </p>
          <ul className="mt-2 space-y-1">
            {undescribed.map((name) => (
              <li key={name} className="flex items-center gap-2">
                <span className="min-w-0 flex-1 truncate font-mono">{name}</span>
                <Button size="sm" variant="ghost" aria-label={`Add details for ${name}`} onClick={() => onJump(name)}>
                  Add details
                </Button>
              </li>
            ))}
          </ul>
        </section>
      ) : null}

      {/* Not a <form>: this sits inside the rules form, and forms cannot nest. Enter in the box creates the label. */}
      <div className="flex flex-wrap items-center gap-2">
        <label htmlFor={inputId} className="sr-only">
          New label name
        </label>
        <Input
          id={inputId}
          value={draft}
          onChange={(event) => setDraft(event.target.value)}
          onKeyDown={(event) => {
            if (event.key === "Enter") void add(event);
          }}
          placeholder="New label name"
          aria-invalid={problem ? true : undefined}
          className="max-w-xs"
        />
        <Button type="button" loading={create.isPending} onClick={(event) => void add(event)}>
          Create label
        </Button>
        {problem ? (
          <p role="alert" className="basis-full text-sm text-danger">
            {problem}
          </p>
        ) : null}
      </div>
    </div>
  );
}
