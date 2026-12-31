import { useQuery, useQueryClient } from "@tanstack/react-query";
import { useId, useState, type FormEvent } from "react";
import { api } from "@/api/client";
import { queryKeys } from "@/api/keys";
import type { AiConnection, AiProvider, AiSettings, AiTestResult } from "@/api/models";
import { useApiMutation } from "@/api/mutations";
import { Badge } from "@/components/ui/badge";
import { Banner } from "@/components/ui/banner";
import { Button } from "@/components/ui/button";
import { ConfirmDialog } from "@/components/ui/dialog";
import { Input } from "@/components/ui/input";
import { browser } from "@/features/gmail-connection/browser";
import { LocalAiSection } from "@/features/local-ai/LocalAiSection";
import { Card, Gate } from "@/features/settings/parts";
import { Switch } from "@/features/settings/Switch";
import { aiNotice, SKILL_LIBRARY_KEY } from "@/features/skills/aiNotice";

const select = "h-9 max-w-full rounded-lg border border-border-strong bg-surface px-2 text-sm text-text";
const link = "font-medium text-accent underline underline-offset-2";

const PROBLEMS: Record<NonNullable<AiTestResult["problem"]>, string> = {
  bad_key: "The provider refused the key.",
  out_of_credit: "The account is out of credit, or its spending limit is reached.",
  busy: "The provider is busy. Try again in a minute.",
  down: "The provider could not be reached.",
  model_refused: "The provider refused the request. Try another model.",
  bad_answer: "The model answered, but not in the form Winnowbox needs. Try another model.",
};

const MAIL: Partial<Record<AiSettings["mail"], string>> = {
  connected_off: "This Winnowbox doesn’t let any AI read a connected Gmail, so nothing here applies to your mail yet.",
  connected_clicks: "On your Gmail, AI is only used by Classify and skills you run on emails you tick. Classify all and Fresh Start can’t use it.",
};

/** What answers when the person has chosen none of their own. */
function nobody(mail: AiSettings["mail"]): string {
  if (mail === "owner") return "Winnowbox’s own setup answers Fresh Start and gallery skills, as before. Classify and your own skills still go to Claude.";
  if (mail === "sample") return "No AI of yours. On the made-up sample mail, built-in examples and a simple sorter stand in; nothing is sent anywhere.";
  return "Nobody. No email goes to an AI.";
}

/** The answer to a change is the new state; what asks who answers is asked again. */
function useSettingsChange<V>(send: (vars: V) => Promise<AiSettings>, errorTitle: string, done?: () => void) {
  const client = useQueryClient();
  return useApiMutation<V, AiSettings>({
    send,
    errorTitle,
    onSuccess: (data) => {
      client.setQueryData(queryKeys.aiSettings, data);
      void client.invalidateQueries({ queryKey: queryKeys.status }); // who Classify asks
      void client.invalidateQueries({ queryKey: queryKeys.hostedAi });
      void client.invalidateQueries({ queryKey: SKILL_LIBRARY_KEY });
      void client.invalidateQueries({ queryKey: queryKeys.freshStart });
      done?.();
    },
  });
}

/** The person's own AI account: connect it, choose it, test it, take it away. A key is typed once and never shown again. */
export function AiAccountsCard() {
  const settings = useQuery({ queryKey: queryKeys.aiSettings, queryFn: () => api.get<AiSettings>("/api/ai") });
  return (
    <Card
      id="your-ai-heading"
      title="Your AI"
      intro="Connect your own AI account and choose it, and it answers Classify, your skills and Fresh Start. The provider bills you. A ChatGPT or Claude subscription is not an API key. Or use a model on your own computer."
    >
      <Gate query={settings} what="your AI accounts" rows={3}>
        {(data) => <YourAi data={data} />}
      </Gate>
    </Card>
  );
}

function YourAi({ data }: { data: AiSettings }) {
  const choose = useSettingsChange<string | null>(
    (provider) => api.put("/api/ai/choice", { mode: provider ? "own" : "none", provider }, { idempotent: false }),
    "Couldn't change who answers",
  );
  const byKey = new Map(data.providers.map((p) => [p.key, p]));
  const chosen = data.mode === "own" ? byKey.get(data.provider ?? "") : undefined;
  const warning = MAIL[data.mail];
  return (
    <div className="space-y-4 text-sm text-text">
      {warning ? <Banner tone="warn">{warning}</Banner> : null}
      <div className="flex flex-wrap items-center gap-2 rounded-xl border border-border bg-surface-2 px-3 py-2.5">
        <p className="min-w-0 flex-1 basis-52" role="status" aria-label="Who answers now">
          {data.mode === "hosted" ? (
            "Winnowbox’s hosted AI. Its switch and daily limit are just above."
          ) : chosen ? (
            <>
              <strong className="font-medium">{chosen.name}</strong> answers: {aiNotice(chosen.name, chosen.passes_on)}.
              {data.mail !== "owner"
                ? ""
                : data.classify_with_chosen
                  ? " Your own skills still go to Claude."
                  : " Classify and your own skills still go to Claude."}
            </>
          ) : data.mode === "local" ? (
            <>
              <strong className="font-medium">A model on your own computer</strong> answers. No AI company gets your emails, unless the program on your computer passes them on.
              {data.mail !== "owner"
                ? ""
                : data.classify_with_chosen
                  ? " Your own skills still go to Claude."
                  : " Classify and your own skills still go to Claude."}
            </>
          ) : (
            nobody(data.mail)
          )}
        </p>
        {data.mode !== "none" ? (
          <Button size="sm" loading={choose.isPending} onClick={() => choose.mutate(null)}>
            Stop using it
          </Button>
        ) : null}
      </div>
      {data.mail === "owner" && (chosen || data.mode === "local") ? (
        <ClassifyToo on={data.classify_with_chosen ?? false} name={chosen?.name ?? "the model on your computer"} />
      ) : null}
      {data.connections.length > 0 ? (
        <ul aria-label="Connected AI accounts" className="space-y-2">
          {data.connections.map((connection) => {
            const provider = byKey.get(connection.provider);
            return provider ? (
              <Connected key={connection.provider} connection={connection} provider={provider} inUse={chosen?.key === provider.key} use={() => choose.mutate(provider.key)} />
            ) : null;
          })}
        </ul>
      ) : null}
      {data.can_connect ? <Connect providers={data.providers} /> : <p className="text-muted">AI accounts can&rsquo;t be connected on this Winnowbox yet.</p>}
      <LocalAiSection chosen={data.mode === "local"} />
    </div>
  );
}

/** The owner's Classify stays on Claude unless they switch it over. */
function ClassifyToo({ on, name }: { on: boolean; name: string }) {
  const change = useSettingsChange<boolean>(
    (chosen) => api.put("/api/ai/classify", { chosen }, { idempotent: false }),
    "Couldn't change who classifies",
  );
  const id = useId();
  return (
    <div className="flex items-start gap-3">
      <Switch labelledBy={`${id}-label`} describedBy={`${id}-text`} checked={on} disabled={change.isPending} onCheckedChange={(v) => change.mutate(v)} />
      <div>
        <p id={`${id}-label`} className="font-medium">
          Use {name} for Classify too, instead of Claude
        </p>
        <p id={`${id}-text`} className="text-muted">
          Off: Classify and Classify all go to Claude, as before. On: the emails they sort go to {name}, a few at a time.
        </p>
      </div>
    </div>
  );
}

function Connected({ connection, provider, inUse, use }: { connection: AiConnection; provider: AiProvider; inUse: boolean; use: () => void }) {
  const path = `/api/ai/connections/${connection.provider}`;
  const [asking, setAsking] = useState(false);
  const [removing, setRemoving] = useState(false);
  const [result, setResult] = useState<AiTestResult | null>(null);
  const [other, setOther] = useState<string | null>(null);
  const client = useQueryClient();
  const modelId = useId();
  const test = useApiMutation<void, AiTestResult>({
    send: () => api.post(`${path}/test`, undefined, { idempotent: false }),
    onSuccess: (answer) => {
      setResult(answer);
      void client.invalidateQueries({ queryKey: queryKeys.aiSettings });
    },
    errorTitle: "Couldn't test it",
  });
  const model = useSettingsChange<string>(
    (name) => api.patch(path, { model: name }, { idempotent: false }),
    "Couldn't change the model",
    () => {
      setOther(null);
      setResult(null);
    },
  );
  const remove = useSettingsChange<void>(() => api.delete(path, { idempotent: false }), "Couldn't remove it");
  const models = provider.models.includes(connection.model) ? provider.models : [...provider.models, connection.model];
  return (
    <li aria-label={provider.name} className="space-y-2 rounded-xl border border-border bg-surface-2 px-3 py-2.5">
      <div className="flex flex-wrap items-center gap-2">
        <p className="min-w-0 flex-1 basis-40">
          <strong className="font-medium">{provider.name}</strong> <span className="text-muted">key ending {connection.last4}</span>
        </p>
        {inUse ? <Badge tone="ok">In use</Badge> : null}
        {connection.state === "refused" ? <Badge tone="danger">Key refused</Badge> : null}
      </div>
      <div className="flex flex-wrap items-center gap-2">
        <label htmlFor={modelId} className="text-muted">
          Model
        </label>
        <select
          id={modelId}
          className={select}
          value={other === null ? connection.model : ""}
          disabled={model.isPending}
          onChange={(e) => (e.target.value ? (setOther(null), model.mutate(e.target.value)) : setOther(""))}
        >
          {models.map((name) => (
            <option key={name} value={name}>
              {name}
            </option>
          ))}
          <option value="">Another model&hellip;</option>
        </select>
        {other !== null ? (
          <form
            className="flex min-w-0 flex-wrap gap-2"
            onSubmit={(e) => {
              e.preventDefault();
              if (other.trim()) model.mutate(other.trim());
            }}
          >
            <Input aria-label="Model name" className="w-56" maxLength={120} value={other} onChange={(e) => setOther(e.target.value)} />
            <Button type="submit" size="sm" disabled={!other.trim()}>
              Save
            </Button>
          </form>
        ) : null}
      </div>
      <div className="flex flex-wrap gap-2">
        {inUse ? null : (
          <Button size="sm" variant="primary" onClick={() => setAsking(true)}>
            Use this
          </Button>
        )}
        <Button size="sm" loading={test.isPending} onClick={() => test.mutate()}>
          Test
        </Button>
        <Button size="sm" variant="ghost" loading={remove.isPending} onClick={() => setRemoving(true)}>
          Remove
        </Button>
      </div>
      {result ? (
        <p role="status" className={result.ok ? "text-ok" : "text-danger"}>
          {result.ok ? "It works. No email was sent for the test." : PROBLEMS[result.problem ?? "down"]}
        </p>
      ) : null}
      <ConfirmDialog
        open={asking}
        onOpenChange={setAsking}
        title={`Send your emails to ${provider.name}?`}
        description={`When you run Classify, a skill or Fresh Start, ${aiNotice(provider.name, provider.passes_on)}. ${provider.data_note}`}
        confirmLabel={`Use ${provider.name}`}
        tone="primary"
        onConfirm={use}
      />
      <ConfirmDialog
        open={removing}
        onOpenChange={setRemoving}
        title={`Remove ${provider.name}?`}
        description="Winnowbox deletes its copy of the key. The key still works at the provider until you delete it there."
        confirmLabel="Remove"
        onConfirm={() => remove.mutate()}
      />
    </li>
  );
}

function Connect({ providers }: { providers: AiProvider[] }) {
  const [name, setName] = useState(providers[0]?.key ?? "");
  const [key, setKey] = useState("");
  const [confirmed, setConfirmed] = useState(false);
  const providerId = useId();
  const keyId = useId();
  const provider = providers.find((p) => p.key === name);
  const add = useSettingsChange<void>(
    () => api.put(`/api/ai/connections/${name}`, { key: key.trim(), confirmed }, { idempotent: false }),
    "Couldn't connect it",
    () => setKey(""),
  );
  const signIn = useApiMutation<void, { url: string }>({
    send: () => api.post("/api/ai/openrouter/start", undefined, { idempotent: false }),
    onSuccess: ({ url }) => browser.assign(url),
    errorTitle: "Couldn't start signing in",
  });
  if (!provider) return null;
  const submit = (event: FormEvent) => {
    event.preventDefault();
    add.mutate();
  };
  return (
    <form onSubmit={submit} aria-label="Connect an AI account" className="space-y-3 rounded-xl border border-border px-3 py-3">
      <div className="flex flex-wrap items-center gap-2">
        <label htmlFor={providerId} className="font-medium">
          Connect
        </label>
        <select
          id={providerId}
          className={select}
          value={name}
          onChange={(e) => {
            setName(e.target.value);
            setKey("");
            setConfirmed(false);
          }}
        >
          {providers.map((p) => (
            <option key={p.key} value={p.key}>
              {p.name}
            </option>
          ))}
        </select>
      </div>
      <p className="text-muted">
        Emails go to {provider.name}
        {provider.passes_on ? " and to the company that runs the model" : ""}. {provider.data_note}
      </p>
      {provider.sign_in ? (
        <Button variant="primary" loading={signIn.isPending} onClick={() => signIn.mutate()}>
          Sign in with {provider.name}
        </Button>
      ) : null}
      <p className="text-muted">
        {provider.key_help}{" "}
        <a href={provider.key_url} target="_blank" rel="noopener noreferrer" className={link}>
          Get a key
        </a>
      </p>
      <div className="flex flex-wrap items-center gap-2">
        <label htmlFor={keyId}>API key</label>
        <Input
          id={keyId}
          type="password"
          autoComplete="off"
          spellCheck={false}
          maxLength={400}
          className="w-64 max-w-full"
          value={key}
          onChange={(e) => setKey(e.target.value)}
        />
        <Button type="submit" loading={add.isPending} disabled={key.trim().length < 8 || (provider.confirm !== null && !confirmed)}>
          Connect
        </Button>
      </div>
      {provider.confirm ? (
        <label className="flex cursor-pointer items-start gap-2">
          <input type="checkbox" checked={confirmed} onChange={(e) => setConfirmed(e.target.checked)} className="mt-0.5 accent-[var(--color-accent)]" />
          {provider.confirm}
        </label>
      ) : null}
      <p className="text-xs text-muted">The key is checked without sending any email, then kept encrypted. You won&rsquo;t see it again here.</p>
    </form>
  );
}
