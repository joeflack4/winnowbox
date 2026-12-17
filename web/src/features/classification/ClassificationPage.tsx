import { useId, useState } from "react";
import { isRunnerReady, useClassification, useLabels, useSettings, useStatus } from "@/api/hooks";
import type { Classification } from "@/api/models";
import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import { ConfirmDialog } from "@/components/ui/dialog";
import { Input, Textarea } from "@/components/ui/input";
import { useToast } from "@/components/ui/toast";
import { useMarkSynced, useSaveClassification, useSendToClaude } from "@/features/settings/hooks";
import { Card, Gate, ListSkeleton, PageHeader } from "@/features/settings/parts";
import { RunProgress } from "@/features/settings/RunProgress";
import { mergeOrder } from "@/features/settings/reorder";
import { Switch } from "@/features/settings/Switch";
import { NavigationGuard } from "./NavigationGuard";
import { EMPTY_CATEGORY, baseLabelNames, categoryNames, draftFrom, problemsIn, toInput, type CategoryDraft, type RulesDraft } from "./rules";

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
            />
          )
        }
      </Gate>
    </div>
  );
}

function RulesForm({ data, labelNames, labelsFailed }: { data: Classification; labelNames: string[]; labelsFailed: boolean }) {
  const names = categoryNames(labelNames, data.categories);
  const [draft, setDraft] = useState<RulesDraft>(() => draftFrom(data));
  const [tried, setTried] = useState(false);
  const save = useSaveClassification();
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
        {names.length === 0 ? (
          <p className="text-sm text-muted">You have no labels yet. Create one in Settings, then come back to describe it.</p>
        ) : (
          <ul aria-label="Categories" className="space-y-3">
            {names.map((name) => (
              <CategoryEditor key={name} name={name} value={draft.categories[name] ?? EMPTY_CATEGORY} onChange={(patch) => setCategory(name, patch)} />
            ))}
          </ul>
        )}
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

      <div className="sticky bottom-0 z-10 -mx-1 flex flex-wrap items-center gap-3 rounded-xl border border-border bg-surface/95 px-4 py-3 backdrop-blur">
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
      <SkillStatus data={data} dirty={dirty} />
    </form>
  );
}

function CategoryEditor({ name, value, onChange }: { name: string; value: CategoryDraft; onChange: (patch: Partial<CategoryDraft>) => void }) {
  const base = useId();
  return (
    <li>
      <fieldset className="rounded-xl border border-border bg-surface-2 p-3">
        <legend className="px-1 font-mono text-sm text-text">{name}</legend>
        <div className="space-y-2.5">
          <div>
            <label htmlFor={`${base}-d`} className="mb-1 block text-xs font-medium text-muted">
              Description
            </label>
            <Textarea id={`${base}-d`} value={value.description} maxLength={1000} onChange={(event) => onChange({ description: event.target.value })} className="min-h-16" />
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
        </div>
      </fieldset>
    </li>
  );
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
