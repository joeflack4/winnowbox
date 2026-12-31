import { getLocalConfig, KINDS, type LocalConfig, validPort } from "./config";

/**
 * The browser's own requests to a model on this computer. Winnowbox's server never makes them.
 *
 * The address is always 127.0.0.1 and one of five paths (the Content-Security-Policy allows no other: keep in step
 * with LOCAL_AI_PATHS in app/main.py); a person chooses only a port. No cookie, no referrer and no redirect.
 */
export const LOCAL_AI_PATHS = ["/api/tags", "/api/show", "/api/chat", "/v1/models", "/v1/chat/completions"] as const;
type Path = (typeof LOCAL_AI_PATHS)[number];

export type LocalProblem =
  | "unsupported"
  | "denied"
  | "nothing"
  | "not_allowed"
  | "key"
  | "model"
  | "cloud"
  | "too_long"
  | "slow"
  | "bad_answer"
  | "setup";

export function problemWords(problem: LocalProblem, config: LocalConfig | null): string {
  const server = config ? KINDS[config.kind].name : "the model server";
  const port = config?.port ?? "";
  return {
    unsupported: "This browser can't reach a model on your computer. Use Chrome, Edge or Firefox on a computer; Safari blocks it.",
    denied: "The browser isn't letting Winnowbox reach your computer. Allow local network access for this site in the browser's site settings, then try again.",
    nothing: `Nothing answered on port ${port}. Check that ${server} is running and that the port is right. A permission question from the browser that was closed without an answer can look the same.`,
    not_allowed: `Something answers on port ${port}, but it isn't letting this site in. Follow the steps in Settings, then restart ${server}.`,
    key: `${server} wants a key. Paste its API token in Settings.`,
    model: "That model isn't on this computer. Test again in Settings and choose one from the list.",
    cloud: "That model runs in a company's cloud, not on your computer. Choose another in Settings.",
    too_long: "That is too much text for this model. Try fewer emails, or give the model a larger context.",
    slow: "The model took too long. Try fewer emails or a smaller model.",
    bad_answer: "The model's answer couldn't be used. Try again, or choose another model.",
    setup: "No model is set up in this browser yet. Set one up in Settings, under Your AI.",
  }[problem];
}

export class LocalAiError extends Error {
  readonly problem: LocalProblem;
  constructor(problem: LocalProblem) {
    super(problem);
    this.name = "LocalAiError";
    this.problem = problem;
  }
}

/** Desktop Chrome, Edge and Firefox. Safari (and every browser on an iPhone or iPad) blocks the request. */
export function browserSupported(agent: string = navigator.userAgent, touchPoints: number = navigator.maxTouchPoints ?? 0): boolean {
  if (/iPhone|iPad|iPod|Android/i.test(agent) || (/Macintosh/.test(agent) && touchPoints > 1)) return false;
  return !(/Safari/.test(agent) && !/Chrome|Chromium|Firefox|Edg\/|OPR\//.test(agent));
}

/** Why this browser can't ask a model on this computer at all, or ``null``. Known before anything is started. */
export function cannotAsk(): string | null {
  if (!browserSupported()) return problemWords("unsupported", null);
  return getLocalConfig() ? null : problemWords("setup", null);
}

export function localAddress(port: number, path: Path): string {
  if (!validPort(port)) throw new LocalAiError("setup");
  return `http://127.0.0.1:${port}${path}`;
}

/** How long one request may take, and how long a probe may. */
export const ASK_MS = 4 * 60_000;
const LOOK_MS = 30_000;
const MAX_REPLY_CHARS = 2_000_000;

async function permissionDenied(): Promise<boolean> {
  for (const name of ["loopback-network", "local-network-access"]) {
    try {
      return (await navigator.permissions.query({ name: name as PermissionName })).state === "denied";
    } catch {
      // this browser doesn't know that name
    }
  }
  return false;
}

/** A failed request says nothing about why. This asks, sending nothing, whether anything listens at all. */
async function whyUnreachable(config: LocalConfig): Promise<LocalProblem> {
  if (await permissionDenied()) return "denied";
  try {
    await fetch(localAddress(config.port, "/v1/models"), {
      mode: "no-cors", // the answer can't be read; that one came at all is what counts
      credentials: "omit",
      referrerPolicy: "no-referrer",
      cache: "no-store",
      signal: AbortSignal.timeout(5000),
    });
    return "not_allowed";
  } catch {
    return (await permissionDenied()) ? "denied" : "nothing";
  }
}

interface Reply {
  status: number;
  text: string;
}

async function call(config: LocalConfig, key: string, path: Path, body: unknown, signal: AbortSignal | undefined, ms: number): Promise<Reply> {
  if (!browserSupported()) throw new LocalAiError("unsupported");
  const timeout = AbortSignal.timeout(ms);
  const headers: Record<string, string> = {};
  if (body !== undefined) headers["Content-Type"] = "application/json";
  if (key && config.kind !== "ollama") headers.Authorization = `Bearer ${key}`;
  try {
    const response = await fetch(localAddress(config.port, path), {
      method: body === undefined ? "GET" : "POST",
      headers,
      body: body === undefined ? undefined : JSON.stringify(body),
      redirect: "error",
      credentials: "omit",
      referrerPolicy: "no-referrer",
      cache: "no-store",
      signal: signal ? AbortSignal.any([signal, timeout]) : timeout,
    });
    const text = await response.text();
    if (text.length > MAX_REPLY_CHARS) throw new LocalAiError("bad_answer");
    return { status: response.status, text };
  } catch (error) {
    if (error instanceof LocalAiError || signal?.aborted) throw error;
    if (timeout.aborted) throw new LocalAiError("slow");
    throw new LocalAiError(await whyUnreachable(config));
  }
}

type Json = Record<string, unknown>;

function parsed(reply: Reply): Json {
  if (reply.status === 401 || reply.status === 403) throw new LocalAiError("key");
  if (reply.status !== 200) {
    const said = reply.text.slice(0, 2000).toLowerCase();
    if (/context (length|window|size)|too (long|large)|exceed/.test(said)) throw new LocalAiError("too_long");
    if (reply.status === 404 || said.includes("model")) throw new LocalAiError("model");
    throw new LocalAiError("bad_answer");
  }
  try {
    const value: unknown = JSON.parse(reply.text);
    if (typeof value === "object" && value !== null) return value as Json;
  } catch {
    // not JSON
  }
  throw new LocalAiError("bad_answer");
}

const CLOUD_NAME = /[:-]cloud$/i;
/** A server can list, or answer with, a model that runs on somebody else's: the text would leave this computer. */
const inCloud = (model: Json) => Boolean(model.remote_host || model.remote_model) || CLOUD_NAME.test(String(model.name ?? model.model ?? model.id ?? ""));

/** The models on this computer. Embedding models can't answer, and cloud models aren't on this computer. */
export async function listModels(config: LocalConfig, key: string, signal?: AbortSignal): Promise<string[]> {
  const ollama = config.kind === "ollama";
  const data = parsed(await call(config, key, ollama ? "/api/tags" : "/v1/models", undefined, signal, LOOK_MS));
  const list = (ollama ? data.models : data.data) as unknown;
  if (!Array.isArray(list)) throw new LocalAiError("bad_answer");
  return (list as Json[])
    .filter((model) => !inCloud(model))
    .map((model) => String((ollama ? model.name : model.id) ?? ""))
    .filter((name) => name && name.length <= 200 && !/embed/i.test(name));
}

export interface ModelRequest {
  system: string;
  user: string;
  answer_schema: Record<string, unknown>;
  max_tokens: number;
}

/** The largest context that is asked for. */
export const MAX_CONTEXT = 32_768;

/** An estimate on the high side: about three letters of English, or one of Chinese, make a token. */
export const tokensIn = (text: string) => Math.ceil(new TextEncoder().encode(text).length / 2.5);

/** The context a request needs, or ``null`` when it is more than ``most``. */
export function contextFor(prompt: string, answerTokens: number, most: number = MAX_CONTEXT): number | null {
  const need = tokensIn(prompt) + 200 + answerTokens;
  const size = Math.max(4096, Math.ceil(need / 1024) * 1024);
  return need > most ? null : Math.min(size, most);
}

/** Some models wrap their JSON in a code fence. The server checks what is inside like any answer. */
const unfenced = (text: string) => text.trim().replace(/^```(?:json)?\s*/i, "").replace(/\s*```$/, "");

/**
 * One answer. ``again``: the second try. Ollama is then left to think as it likes, because some of its versions
 * ignore the asked-for form of the answer when thinking is switched off.
 */
export async function askModel(config: LocalConfig, key: string, request: ModelRequest, again: boolean, signal: AbortSignal): Promise<string> {
  const system = `${request.system}\n\nThe JSON schema of your answer:\n${JSON.stringify(request.answer_schema)}`;
  const messages = [
    { role: "system", content: system },
    { role: "user", content: request.user },
  ];
  const prompt = system + request.user;
  return config.kind === "ollama"
    ? askOllama(config, request, messages, prompt, again, signal)
    : askOpenAi(config, key, request, messages, prompt, signal);
}

async function askOllama(config: LocalConfig, request: ModelRequest, messages: object[], prompt: string, again: boolean, signal: AbortSignal): Promise<string> {
  if (CLOUD_NAME.test(config.model)) throw new LocalAiError("cloud");
  const shown = parsed(await call(config, "", "/api/show", { model: config.model }, signal, LOOK_MS));
  if (inCloud(shown)) throw new LocalAiError("cloud");
  const info = (shown.model_info ?? {}) as Json;
  const trained = Object.entries(info).find(([name]) => name.endsWith(".context_length"))?.[1];
  // Ollama cuts a prompt that doesn't fit without a word, so it is refused here instead.
  const context = contextFor(prompt, request.max_tokens, typeof trained === "number" ? Math.min(trained, MAX_CONTEXT) : MAX_CONTEXT);
  if (context === null) throw new LocalAiError("too_long");
  const body = {
    model: config.model,
    messages,
    stream: false,
    format: request.answer_schema,
    options: { num_ctx: context, num_predict: request.max_tokens, temperature: 0 },
  };
  let reply = await call(config, "", "/api/chat", again ? body : { ...body, think: false }, signal, ASK_MS);
  if (!again && reply.status === 400 && /think/i.test(reply.text)) reply = await call(config, "", "/api/chat", body, signal, ASK_MS);
  const data = parsed(reply);
  if (inCloud(data)) throw new LocalAiError("cloud"); // too late to keep the text here, not to say so
  const used = Number(data.prompt_eval_count ?? 0) + Number(data.eval_count ?? 0);
  if (data.done_reason === "length" || used >= context) throw new LocalAiError("too_long");
  const content = (data.message as Json | undefined)?.content;
  if (typeof content !== "string") throw new LocalAiError("bad_answer");
  return unfenced(content);
}

async function askOpenAi(config: LocalConfig, key: string, request: ModelRequest, messages: object[], prompt: string, signal: AbortSignal): Promise<string> {
  if (CLOUD_NAME.test(config.model)) throw new LocalAiError("cloud");
  if (contextFor(prompt, request.max_tokens) === null) throw new LocalAiError("too_long");
  const data = parsed(
    await call(
      config,
      key,
      "/v1/chat/completions",
      {
        model: config.model,
        messages,
        stream: false,
        temperature: 0,
        max_tokens: request.max_tokens,
        response_format: { type: "json_schema", json_schema: { name: "answer", strict: true, schema: request.answer_schema } },
      },
      signal,
      ASK_MS,
    ),
  );
  if (inCloud(data)) throw new LocalAiError("cloud");
  const choice = (Array.isArray(data.choices) ? data.choices[0] : undefined) as Json | undefined;
  const read = Number((data.usage as Json | undefined)?.prompt_tokens ?? 0);
  // The context here is set when the model is loaded. Far fewer tokens than the text can be means it was cut.
  if (choice?.finish_reason === "length" || (read > 0 && read < new TextEncoder().encode(prompt).length / 10)) throw new LocalAiError("too_long");
  const content = (choice?.message as Json | undefined)?.content;
  if (typeof content !== "string") throw new LocalAiError("bad_answer");
  return unfenced(content);
}
