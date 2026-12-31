import { useQuery } from "@tanstack/react-query";
import { Plus } from "lucide-react";
import { useState } from "react";
import { Link } from "react-router-dom";
import { api } from "@/api/client";
import { queryKeys } from "@/api/keys";
import type { Action } from "@/api/models";
import { useApiMutation } from "@/api/mutations";
import type { components } from "@/api/types";
import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import { Gate, PageHeader } from "@/features/settings/parts";
import { aiNotice, SKILL_LIBRARY_KEY, skillLibraryQuery } from "./aiNotice";
import { SkillAnswerView } from "./SkillAnswerView";

type Skill = components["schemas"]["LibrarySkill"];
type Trial = components["schemas"]["SkillTrial"];


/** The skill gallery: Winnowbox's own skills, what each reads and changes, a try on made-up mail, and Add. */
export function SkillsPage() {
  const library = useQuery(skillLibraryQuery);
  return (
    <div className="pb-10">
      <PageHeader
        title="Skill gallery"
        intro={
          <>
            Ready-made skills, all made by Winnowbox. Add one and it becomes a button on your emails. You can remove it on the{" "}
            <Link to="/actions" className="text-accent hover:underline">
              Actions
            </Link>{" "}
            page, and its answers show under Runs.
          </>
        }
      />
      <Gate query={library} what="the skills" rows={4}>
        {({ skills, can_run, ai_service, ai_passes_on }) => (
          <>
            {ai_service ? <p className="mb-3 text-sm text-text">When you run a skill on your mail, {aiNotice(ai_service, ai_passes_on)}.</p> : null}
            {can_run ? null : <p className="mb-3 text-sm text-muted">These skills can&apos;t run with your current AI. Choose your own in Settings, under Your AI. You can still try them on made-up mail.</p>}
            <ul aria-label="Skills" className="grid gap-3 md:grid-cols-2">
              {skills.map((skill) => (
                <SkillCard key={skill.slug} skill={skill} canRun={can_run} />
              ))}
            </ul>
          </>
        )}
      </Gate>
    </div>
  );
}

function SkillCard({ skill, canRun }: { skill: Skill; canRun: boolean }) {
  const [shown, setShown] = useState(false);
  const trial = useApiMutation<void, Trial>({
    send: () => api.get(`/api/skill-library/${skill.slug}/example`),
    errorTitle: "Couldn't try the skill",
    onSuccess: () => setShown(true),
  });
  const add = useApiMutation<void, Action>({
    send: (_vars, ctx) => api.post(`/api/skill-library/${skill.slug}/add`, undefined, { idempotencyKey: ctx.key }),
    invalidate: [SKILL_LIBRARY_KEY, queryKeys.actions, queryKeys.inbox],
    errorTitle: "Couldn't add the skill",
  });
  const added = skill.action_id !== null;
  return (
    <li aria-label={skill.button} className="space-y-3 rounded-2xl border border-border bg-surface p-4">
      <h2 className="font-serif text-lg font-semibold text-text">{skill.button}</h2>
      <p className="text-sm text-muted">{skill.description}</p>
      <dl className="grid grid-cols-[max-content_1fr] gap-x-3 gap-y-1 text-sm">
        <dt className="text-muted">Reads</dt>
        <dd className="text-text">{skill.reads_words}</dd>
        <dt className="text-muted">Changes</dt>
        <dd className="text-text">{skill.changes_words}</dd>
        <dt className="text-muted">Gives you</dt>
        <dd className="text-text">{skill.answer_words}</dd>
      </dl>
      <details className="text-sm">
        <summary className="cursor-pointer text-muted">What the AI is told</summary>
        <p className="mt-1 whitespace-pre-wrap text-text">{skill.instructions}</p>
      </details>
      <div className="flex flex-wrap items-center gap-2">
        <Button size="sm" loading={trial.isPending} onClick={() => (shown ? setShown(false) : trial.mutate())}>
          {shown ? "Hide the example" : "Try on made-up mail"}
        </Button>
        {added ? (
          <Badge tone="ok">Added</Badge>
        ) : (
          <Button variant="primary" size="sm" disabled={!canRun} loading={add.isPending} onClick={() => add.mutate()}>
            <Plus aria-hidden className="size-4" />
            Add as a button
          </Button>
        )}
      </div>
      {shown && trial.data ? (
        <section aria-label={`Example for ${skill.button}`} className="space-y-2 rounded-xl border border-border p-3">
          <p className="text-xs font-medium text-muted">Tried on made-up mail. Your own mail was not read.</p>
          <ul className="list-disc pl-5 text-xs text-muted">
            {trial.data.emails.map((email) => (
              <li key={email.thread_id}>{email.subject}</li>
            ))}
          </ul>
          <SkillAnswerView answer={trial.data.answer} subjects={new Map(trial.data.emails.map((e) => [e.thread_id, e.subject]))} />
        </section>
      ) : null}
    </li>
  );
}
