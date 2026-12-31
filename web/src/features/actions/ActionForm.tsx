import { useQueryClient } from "@tanstack/react-query";
import { useId, useState, type FormEvent, type ReactNode } from "react";
import { isRunnerReady, useSession, useSkills, useStatus } from "@/api/hooks";
import { queryKeys } from "@/api/keys";
import type { Action, ActionInput } from "@/api/models";
import { useCreateAction, useUpdateAction } from "@/api/mutations";
import { Button } from "@/components/ui/button";
import { Dialog } from "@/components/ui/dialog";
import { Input, Textarea } from "@/components/ui/input";
import { useToast } from "@/components/ui/toast";
import { formatSyncedAt } from "@/features/inbox/format";
import { useRefreshSkills } from "@/features/settings/hooks";
import { RunProgress } from "@/features/settings/RunProgress";
import { Switch } from "@/features/settings/Switch";
import { IconPicker } from "./IconPicker";
import { SkillCombobox } from "./SkillCombobox";
import { INPUT_MODES } from "./where";

type Where = "all" | "uncategorized" | "label_prefix";

interface Errors {
  label?: string;
  skill?: string;
  prefix?: string;
  extra?: string;
}

/** What the form shows when it opens: the action's values, or sensible blanks for a new one. */
function initial(action: Action | undefined) {
  const visibility = action?.visibility;
  return {
    label: action?.label ?? "",
    icon: action?.icon ?? "sparkles",
    skill: action?.skill ?? "",
    extra: action?.extra_prompt ?? "",
    mode: action?.input_mode ?? ("last_message" as Action["input_mode"]),
    where: (visibility?.type === "uncategorized" || visibility?.type === "label_prefix" ? visibility.type : "all") as Where,
    prefix: visibility?.type === "label_prefix" ? visibility.prefix : "",
    draft: action?.draft ?? false,
    together: action?.together ?? true,
  };
}

/** Check the form (guide 9.7). The server checks again. */
export function validate(values: ReturnType<typeof initial>): Errors {
  const errors: Errors = {};
  const label = values.label.trim();
  if (!label) errors.label = "Give the action a label.";
  else if (label.length > 60) errors.label = "Use 60 characters or fewer.";
  if (!values.skill.trim() && !values.draft) errors.skill = "Pick a skill, or turn on Draft to finish this later.";
  else if (values.skill.trim().length > 200) errors.skill = "Use 200 characters or fewer.";
  if (values.where === "label_prefix" && !values.prefix.trim()) errors.prefix = "Type the text the label names start with.";
  if (values.extra.length > 4000) errors.extra = "Use 4000 characters or fewer.";
  return errors;
}

function toInput(values: ReturnType<typeof initial>): ActionInput {
  return {
    label: values.label.trim(),
    icon: values.icon,
    skill: values.skill.trim() || null,
    extra_prompt: values.extra,
    input_mode: values.mode,
    visibility: values.where === "label_prefix" ? { type: "label_prefix", prefix: values.prefix.trim() } : { type: values.where },
    draft: values.draft,
    together: values.together,
  };
}

/** Why this skill takes one email per AI call whatever the setting, or null when it can take several. */
function onlyOneReason(skill: string, action: Action | undefined): string | null {
  if (skill === "list-job-postings-from-email") return "This skill takes one email per AI call: its list of jobs is for that email alone.";
  if (action && action.skill === skill && skill.startsWith("winnowbox:") && action.per_call_limit === 1) {
    return "This skill takes one email per AI call, so nothing from one email ends up in another\u2019s answer. Tick several and each gets its own call.";
  }
  return null;
}

function Field({ id, label, hint, error, children }: { id: string; label: string; hint?: ReactNode; error?: string; children: ReactNode }) {
  return (
    <div>
      <label htmlFor={id} className="mb-1 block text-sm font-medium text-text">
        {label}
      </label>
      {children}
      {hint ? (
        <p id={`${id}-hint`} className="mt-1 text-xs text-muted">
          {hint}
        </p>
      ) : null}
      {error ? (
        <p id={`${id}-error`} role="alert" className="mt-1 text-sm text-danger">
          {error}
        </p>
      ) : null}
    </div>
  );
}

export interface ActionFormProps {
  /** The action to edit; leave out to make a new one. */
  action?: Action;
  onClose: () => void;
}

/** The new and edit form, in a dialog. It closes only after the server has saved. */
export function ActionForm({ action, onClose }: ActionFormProps) {
  const [values, setValues] = useState(() => initial(action));
  const [errors, setErrors] = useState<Errors>({});
  const create = useCreateAction();
  const update = useUpdateAction();
  const { toast } = useToast();
  const ids = { label: useId(), skill: useId(), extra: useId(), prefix: useId(), draft: useId(), mode: useId(), where: useId(), together: useId() };
  const set = <K extends keyof typeof values>(key: K, value: (typeof values)[K]) => setValues((all) => ({ ...all, [key]: value }));
  const saving = create.isPending || update.isPending;
  const oneOnly = onlyOneReason(values.skill.trim(), action);
  /** The most emails a call of this skill takes, when a listing says (a new action has no listing). */
  const most = action && action.skill === values.skill && action.per_call_limit > 1 ? action.per_call_limit : null;
  const describe = (key: keyof Errors, id: string, hint?: boolean) =>
    [errors[key] ? `${id}-error` : null, hint ? `${id}-hint` : null].filter(Boolean).join(" ") || undefined;

  const submit = async (event: FormEvent) => {
    event.preventDefault();
    const found = validate(values);
    setErrors(found);
    const first = (["label", "skill", "prefix", "extra"] as const).find((key) => found[key]);
    if (first) {
      document.getElementById(ids[first === "extra" ? "extra" : first])?.focus();
      return;
    }
    try {
      const input = toInput(values);
      const saved = action ? await update.mutateAsync({ id: action.id, patch: input }) : await create.mutateAsync(input);
      toast({ title: action ? `Saved ${saved.label}` : `Created ${saved.label}`, tone: "ok" });
      onClose();
    } catch {
      // The toast already says why; the form stays open with what was typed.
    }
  };

  return (
    <Dialog
      open
      onOpenChange={(open) => !open && !saving && onClose()}
      title={action ? `Edit ${action.label}` : "New action"}
      description="An action is a button on your emails that asks Claude to run a skill."
      className="max-w-xl"
    >
      <form onSubmit={(event) => void submit(event)} noValidate className="space-y-4">
        <Field id={ids.label} label="Label" error={errors.label}>
          <Input
            id={ids.label}
            value={values.label}
            maxLength={60}
            onChange={(event) => set("label", event.target.value)}
            aria-invalid={errors.label ? true : undefined}
            aria-describedby={describe("label", ids.label)}
          />
        </Field>

        <fieldset className="space-y-1">
          <legend className="mb-1 text-sm font-medium text-text">Icon</legend>
          <IconPicker value={values.icon} onChange={(name) => set("icon", name)} />
        </fieldset>

        <div>
          <label htmlFor={ids.skill} className="mb-1 block text-sm font-medium text-text">
            Skill
          </label>
          <SkillField
            id={ids.skill}
            value={values.skill}
            onChange={(value) => set("skill", value)}
            describedBy={describe("skill", ids.skill, true)}
            invalid={Boolean(errors.skill)}
          />
          <p id={`${ids.skill}-hint`} className="mt-1 text-xs text-muted">
            The name of a skill on your Claude account. You can type one that isn&rsquo;t in the list.
          </p>
          {errors.skill ? (
            <p id={`${ids.skill}-error`} role="alert" className="mt-1 text-sm text-danger">
              {errors.skill}
            </p>
          ) : null}
        </div>

        <Field id={ids.extra} label="Extra instructions (optional)" error={errors.extra} hint="Added to the request. Leave it empty to just run the skill.">
          <Textarea
            id={ids.extra}
            value={values.extra}
            onChange={(event) => set("extra", event.target.value)}
            aria-invalid={errors.extra ? true : undefined}
            aria-describedby={describe("extra", ids.extra, true)}
          />
        </Field>

        <fieldset>
          <legend className="mb-1 text-sm font-medium text-text">What to pass to Claude</legend>
          <div className="space-y-1.5">
            {INPUT_MODES.map((mode) => (
              <label key={mode.value} className="grid cursor-pointer grid-cols-[auto_1fr] items-start gap-x-2.5 rounded-lg border border-border p-2.5 has-[:checked]:border-accent/60 has-[:checked]:bg-accent/5">
                <input
                  type="radio"
                  name={ids.mode}
                  value={mode.value}
                  checked={values.mode === mode.value}
                  onChange={() => set("mode", mode.value)}
                  className="row-span-2 mt-1 accent-accent"
                />
                <span className="text-sm font-medium">{mode.label}</span>
                <span className="col-start-2 text-xs text-muted">{mode.help}</span>
              </label>
            ))}
          </div>
        </fieldset>

        <fieldset>
          <legend className="mb-1 text-sm font-medium text-text">When you tick several emails</legend>
          {oneOnly ? (
            <p className="rounded-lg border border-border p-2.5 text-xs text-muted">{oneOnly}</p>
          ) : (
            <div className="space-y-1.5">
              {(
                [
                  [true, "Several emails in one go", `Faster and cheaper: the emails share AI calls${most ? `, up to ${most} in each` : ""}.`],
                  [false, "One email at a time", "Can be more careful, as each email gets a call of its own. Slower, and costs more."],
                ] as const
              ).map(([value, label, help]) => (
                <label key={label} className="grid cursor-pointer grid-cols-[auto_1fr] items-start gap-x-2.5 rounded-lg border border-border p-2.5 has-[:checked]:border-accent/60 has-[:checked]:bg-accent/5">
                  <input
                    type="radio"
                    name={ids.together}
                    checked={values.together === value}
                    onChange={() => set("together", value)}
                    className="row-span-2 mt-1 accent-accent"
                  />
                  <span className="text-sm font-medium">{label}</span>
                  <span className="col-start-2 text-xs text-muted">{help}</span>
                </label>
              ))}
            </div>
          )}
          {!values.skill.startsWith("winnowbox:") ? (
            <p className="mt-1.5 text-xs text-muted">
              Emails that seem to give orders to an AI go apart from the others. With Reference only, and for emails Winnowbox
              hasn&rsquo;t read, it can only check the sender and subject.
            </p>
          ) : null}
        </fieldset>

        <fieldset>
          <legend className="mb-1 text-sm font-medium text-text">Where it shows</legend>
          <div className="space-y-1.5">
            {(
              [
                ["all", "Everywhere", "On every email row."],
                ["uncategorized", "Uncategorized only", "Only on emails that have no label yet."],
                ["label_prefix", "Labels starting with some text", "On emails whose label starts with the text you type, such as job."],
              ] as const
            ).map(([value, label, help]) => (
              <label key={value} className="grid cursor-pointer grid-cols-[auto_1fr] items-start gap-x-2.5 rounded-lg border border-border p-2.5 has-[:checked]:border-accent/60 has-[:checked]:bg-accent/5">
                <input
                  type="radio"
                  name={ids.where}
                  value={value}
                  checked={values.where === value}
                  onChange={() => set("where", value)}
                  className="row-span-2 mt-1 accent-accent"
                />
                <span className="text-sm font-medium">{label}</span>
                <span className="col-start-2 text-xs text-muted">{help}</span>
              </label>
            ))}
          </div>
          {values.where === "label_prefix" ? (
            <div className="mt-2">
              <label htmlFor={ids.prefix} className="mb-1 block text-sm font-medium text-text">
                Label starts with
              </label>
              <Input
                id={ids.prefix}
                value={values.prefix}
                onChange={(event) => set("prefix", event.target.value)}
                aria-invalid={errors.prefix ? true : undefined}
                aria-describedby={describe("prefix", ids.prefix)}
              />
              {errors.prefix ? (
                <p id={`${ids.prefix}-error`} role="alert" className="mt-1 text-sm text-danger">
                  {errors.prefix}
                </p>
              ) : null}
            </div>
          ) : null}
        </fieldset>

        <div className="flex items-start gap-3 rounded-xl border border-border p-3">
          <Switch checked={values.draft} onCheckedChange={(checked) => set("draft", checked)} labelledBy={`${ids.draft}-label`} describedBy={`${ids.draft}-help`} />
          <div>
            <p id={`${ids.draft}-label`} className="text-sm font-medium">
              Draft
            </p>
            <p id={`${ids.draft}-help`} className="text-xs text-muted">
              A draft never shows on your emails. Turn Draft off to publish it. A draft with no skill can&rsquo;t be published.
            </p>
          </div>
        </div>

        <div className="flex justify-end gap-2 border-t border-border pt-3">
          <Button variant="ghost" onClick={onClose} disabled={saving}>
            Cancel
          </Button>
          <Button type="submit" variant="primary" loading={saving}>
            {action ? "Save changes" : "Create action"}
          </Button>
        </div>
      </form>
    </Dialog>
  );
}

/** The skill box with suggestions and the Refresh skills button. */
function SkillField({
  id,
  value,
  onChange,
  describedBy,
  invalid,
}: {
  id: string;
  value: string;
  onChange: (value: string) => void;
  describedBy?: string;
  invalid: boolean;
}) {
  const skills = useSkills();
  const status = useStatus();
  const client = useQueryClient();
  const refresh = useRefreshSkills();
  const [runId, setRunId] = useState<string | null>(null);
  const { toast } = useToast();
  const reasonId = useId();
  const ready = isRunnerReady(status.data);
  // Reading the skills of a Claude account is for the owner alone.
  const owner = useSession().data?.user.is_owner ?? true;
  const reason = status.data
    ? "Claude isn't connected, so the list can't be refreshed. Suggestions below still work, and you can type any skill name."
    : "Checking whether Claude is connected.";

  const start = () => {
    if (!ready || refresh.isPending) return;
    refresh.mutateAsync().then(
      (run) => setRunId(run.id),
      () => undefined,
    );
  };

  return (
    <div className="space-y-2">
      <SkillCombobox id={id} value={value} onChange={onChange} suggestions={skills.data?.skills ?? []} describedBy={describedBy} invalid={invalid} />
      {owner ? (
        <>
          <div className="flex flex-wrap items-center gap-x-3 gap-y-1">
            <Button
              size="sm"
              loading={refresh.isPending}
              aria-disabled={!ready || undefined}
              aria-describedby={ready ? undefined : reasonId}
              onClick={start}
            >
              Refresh skills
            </Button>
            {skills.data?.refreshed_at ? <span className="text-xs text-muted">List updated {formatSyncedAt(skills.data.refreshed_at)}</span> : null}
            {skills.isError ? <span className="text-xs text-danger">Couldn&rsquo;t load the suggestions. You can still type a name.</span> : null}
          </div>
          {!ready ? (
            <p id={reasonId} className="text-xs text-muted">
              {reason}
            </p>
          ) : null}
        </>
      ) : null}
      {runId ? (
        <RunProgress
          runId={runId}
          label="Refreshing skills"
          onSettled={(run) => {
            void client.invalidateQueries({ queryKey: queryKeys.skills });
            if (run.status === "completed") toast({ title: "Skill list updated", tone: "ok" });
          }}
        />
      ) : null}
    </div>
  );
}
