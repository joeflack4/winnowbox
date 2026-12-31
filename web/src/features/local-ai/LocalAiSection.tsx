import { useQueryClient } from "@tanstack/react-query";
import { useId, useState } from "react";
import { api } from "@/api/client";
import { queryKeys } from "@/api/keys";
import type { AiSettings } from "@/api/models";
import { Banner } from "@/components/ui/banner";
import { Button } from "@/components/ui/button";
import { SKILL_LIBRARY_KEY } from "@/features/skills/aiNotice";
import { browserSupported, listModels, LocalAiError, problemWords } from "./client";
import { getLocalKey, KINDS, saveLocal, SUGGESTED_MODEL, useLocalConfig, validPort, type LocalKind } from "./config";

const field = "rounded-lg border border-border bg-surface-2 px-2 py-1.5 text-sm text-text";

function Command({ children }: { children: string }) {
  return <pre className="mt-1 rounded-lg bg-surface-3 px-2 py-1.5 font-mono text-xs break-all whitespace-pre-wrap text-text">{children}</pre>;
}

/** The steps that let this site, and no other, ask the model server. Never `*`. */
function Steps({ kind, origin }: { kind: LocalKind; origin: string }) {
  if (kind === "ollama")
    return (
      <div className="space-y-3">
        <p>
          Install Ollama, then fetch a model (about 3 to 4 GB):
        </p>
        <Command>{`ollama pull ${SUGGESTED_MODEL}`}</Command>
        <p>Let Winnowbox in, then restart Ollama.</p>
        <p>
          This opens Ollama&rsquo;s whole API to this site, not only asking a model: its pages could also list, download and delete your models. If
          <code className="font-mono text-xs"> OLLAMA_ORIGINS</code> already has a value, don&rsquo;t replace it: put this address after it, with a comma between.
        </p>
        <div>
          <h4 className="font-medium text-text">Mac</h4>
          <p>In Terminal, then quit Ollama from the menu bar and open it again. After restarting the Mac, run it again.</p>
          <Command>{`launchctl setenv OLLAMA_ORIGINS "${origin}"`}</Command>
          <p>To see what is set now:</p>
          <Command>{`launchctl getenv OLLAMA_ORIGINS`}</Command>
          <p>To undo it (or set it again without this address), then reopen Ollama:</p>
          <Command>{`launchctl unsetenv OLLAMA_ORIGINS`}</Command>
        </div>
        <div>
          <h4 className="font-medium text-text">Windows</h4>
          <p>Quit Ollama from the taskbar. In Windows settings, search for &ldquo;environment variables&rdquo; and add this one for your account. Then start Ollama.</p>
          <Command>{`OLLAMA_ORIGINS=${origin}`}</Command>
          <p>To undo it, take this address out of the variable (delete the variable if nothing is left) and restart Ollama.</p>
        </div>
        <div>
          <h4 className="font-medium text-text">Linux</h4>
          <Command>{`sudo systemctl edit ollama.service`}</Command>
          <p>Add these lines and save:</p>
          <Command>{`[Service]\nEnvironment="OLLAMA_ORIGINS=${origin}"`}</Command>
          <Command>{`sudo systemctl daemon-reload && sudo systemctl restart ollama`}</Command>
          <p>To undo it, open the same editor, take this address out (delete your lines if nothing is left), and run the last command again.</p>
        </div>
      </div>
    );
  if (kind === "lmstudio")
    return (
      <ol className="list-decimal space-y-1 pl-5">
        <li>In LM Studio, download a model, for example Qwen 3.5 4B, and load it with a context length of 16,000 or more.</li>
        <li>Open the Developer page and start the server.</li>
        <li>In the server&rsquo;s settings, switch on &ldquo;Enable CORS&rdquo; and &ldquo;Require Authentication&rdquo;. Switch on both: CORS alone lets any website ask your model.</li>
        <li>Create an API token there and paste it below.</li>
        <li>LM Studio&rsquo;s LM Link can answer with a model on another computer you linked, at the same address. Winnowbox can&rsquo;t tell: turn LM Link off to keep email on this computer.</li>
        <li>To undo: switch CORS off again and delete the token.</li>
      </ol>
    );
  return (
    <p>
      Start your server on this computer and allow requests from <code className="font-mono text-xs">{origin}</code> only. It must answer{" "}
      <code className="font-mono text-xs">/v1/models</code> and <code className="font-mono text-xs">/v1/chat/completions</code> with a JSON schema. Winnowbox can&rsquo;t
      tell whether your server passes text on to another computer: check that it doesn&rsquo;t. To undo, take this address out of its allowed sites.
    </p>
  );
}

function Setup({ chosen }: { chosen: boolean }) {
  const client = useQueryClient();
  const saved = useLocalConfig();
  const [kind, setKind] = useState<LocalKind>(saved?.kind ?? "ollama");
  const [port, setPort] = useState(String(saved?.port ?? KINDS[saved?.kind ?? "ollama"].port));
  const [key, setKey] = useState(getLocalKey);
  const [models, setModels] = useState<string[] | null>(null);
  const [model, setModel] = useState(saved?.model ?? "");
  const [problem, setProblem] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);
  const number = Number(port);

  if (!browserSupported()) return <Banner tone="warn">{problemWords("unsupported", null)}</Banner>;

  const reset = () => {
    setModels(null);
    setProblem(null);
  };

  const test = async () => {
    reset();
    setBusy(true);
    const config = { kind, port: number, model: model || SUGGESTED_MODEL };
    try {
      const found = await listModels(config, key.trim());
      setModels(found);
      setModel(found.includes(model) ? model : found.includes(SUGGESTED_MODEL) ? SUGGESTED_MODEL : (found[0] ?? ""));
    } catch (error) {
      setProblem(error instanceof LocalAiError ? problemWords(error.problem, config) : "The test didn't work.");
    } finally {
      setBusy(false);
    }
  };

  const use = async () => {
    setBusy(true);
    setProblem(null);
    try {
      saveLocal({ kind, port: number, model }, key.trim());
      client.setQueryData(queryKeys.aiSettings, await api.put<AiSettings>("/api/ai/choice", { mode: "local" }, { idempotent: false }));
      await Promise.all([
        client.invalidateQueries({ queryKey: SKILL_LIBRARY_KEY }),
        client.invalidateQueries({ queryKey: queryKeys.freshStart }),
        client.invalidateQueries({ queryKey: queryKeys.status }), // who Classify asks
        client.invalidateQueries({ queryKey: queryKeys.hostedAi }),
      ]);
    } catch (error) {
      setProblem(error instanceof Error ? error.message : "That didn't work.");
    } finally {
      setBusy(false);
    }
  };

  return (
    <div className="space-y-4 text-sm text-muted">
      {chosen && saved ? <p className="text-text">{saved.model} on this computer is in use.</p> : null}
      {chosen && !saved ? <Banner tone="warn">A model on your computer answers for you, but none is set up in this browser. Set one up here.</Banner> : null}
      <p>
        Your email text goes to no AI company, unless the program on your computer passes it on: your browser hands it to that program. What the model answers (labels, lists, drafts) goes back
        through Winnowbox. Winnowbox doesn&rsquo;t save what it says about your mail.
      </p>
      <p>This works in Chrome, Edge and Firefox on a computer. Safari blocks it. The browser may ask to let this site reach apps on your computer: allow it.</p>
      <div className="flex flex-wrap items-end gap-3">
        <label className="flex flex-col gap-1">
          Program
          <select
            className={field}
            value={kind}
            onChange={(event) => {
              const next = event.target.value as LocalKind;
              setKind(next);
              setPort(String(KINDS[next].port));
              reset();
            }}
          >
            {(Object.keys(KINDS) as LocalKind[]).map((name) => (
              <option key={name} value={name}>
                {KINDS[name].name}
              </option>
            ))}
          </select>
        </label>
        <label className="flex flex-col gap-1">
          Port on this computer
          <input
            className={`${field} w-28`}
            inputMode="numeric"
            value={port}
            onChange={(event) => {
              setPort(event.target.value.replace(/\D/g, "").slice(0, 5));
              reset();
            }}
          />
        </label>
        {kind !== "ollama" ? (
          <label className="flex min-w-0 flex-1 flex-col gap-1">
            API token (stays in this browser)
            <input className={field} type="password" autoComplete="off" value={key} onChange={(event) => setKey(event.target.value)} />
          </label>
        ) : null}
      </div>
      <details open={!saved}>
        <summary className="cursor-pointer font-medium text-text">Steps to let Winnowbox in</summary>
        <div className="mt-2 space-y-2">
          <Steps kind={kind} origin={window.location.origin} />
        </div>
      </details>
      <div className="flex flex-wrap items-center gap-2">
        <Button onClick={() => void test()} loading={busy} disabled={!validPort(number)}>
          Test
        </Button>
        {!validPort(number) ? <span>The port is a number from 1024 to 65535.</span> : null}
      </div>
      {problem ? <Banner tone="danger">{problem}</Banner> : null}
      {models && models.length === 0 ? <Banner tone="warn">It answered, but has no model that can do this. Fetch one first.</Banner> : null}
      {models && models.length > 0 ? (
        <div className="flex flex-wrap items-end gap-3">
          <label className="flex min-w-0 flex-col gap-1">
            Model
            <select className={field} value={model} onChange={(event) => setModel(event.target.value)}>
              {models.map((name) => (
                <option key={name} value={name}>
                  {name === SUGGESTED_MODEL ? `${name} (suggested)` : name}
                </option>
              ))}
            </select>
          </label>
          <Button variant="primary" loading={busy} disabled={!model} onClick={() => void use()}>
            {chosen ? "Save" : "Use this model"}
          </Button>
        </div>
      ) : null}
    </div>
  );
}

/** A model on this computer, inside "Your AI": set it up, test it, choose it. */
export function LocalAiSection({ chosen }: { chosen: boolean }) {
  const titleId = useId();
  return (
    <section aria-labelledby={titleId} className="space-y-3 rounded-xl border border-border px-3 py-3">
      <h3 id={titleId} className="font-medium text-text">
        AI on your own computer
      </h3>
      <Setup chosen={chosen} />
    </section>
  );
}
