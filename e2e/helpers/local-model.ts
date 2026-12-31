// A stand-in for Ollama and LM Studio on this computer, for the local AI tests: their five paths, their CORS
// refusals, and the ways a model lets you down. No model and no network: it hands back words from what it is sent.
import { createServer, type IncomingMessage, type Server, type ServerResponse } from "node:http";

export type Behaviour = "answers" | "closed" | "slow" | "broken" | "cut" | "key";

export interface Seen {
  method: string;
  path: string;
  headers: IncomingMessage["headers"];
  body: string;
}

export class LocalModel {
  behaviour: Behaviour = "answers";
  /** How long an answer takes, in milliseconds. */
  delay = 0;
  seen: Seen[] = [];
  port = 0;
  private server: Server | null = null;

  constructor(private readonly origin: string) {}

  /** The requests that carried emails to the model. */
  asked = () => this.seen.filter((r) => r.method === "POST" && (r.path === "/api/chat" || r.path === "/v1/chat/completions"));

  async start(): Promise<void> {
    this.server = createServer((request, response) => void this.handle(request, response));
    await new Promise<void>((resolve) => this.server!.listen(0, "127.0.0.1", resolve));
    this.port = (this.server.address() as { port: number }).port;
  }

  async stop(): Promise<void> {
    this.server?.closeAllConnections();
    await new Promise<void>((resolve) => this.server?.close(() => resolve()) ?? resolve());
    this.server = null;
  }

  private async handle(request: IncomingMessage, response: ServerResponse): Promise<void> {
    let body = "";
    for await (const chunk of request) body += chunk;
    this.seen.push({ method: request.method ?? "", path: request.url ?? "", headers: request.headers, body });
    // Ollama answers an origin it wasn't told about with 403 and no CORS header, so the page can't read why.
    if (this.behaviour === "closed") return void response.writeHead(403).end();
    const cors = {
      "Access-Control-Allow-Origin": this.origin,
      "Access-Control-Allow-Headers": "Content-Type, Authorization",
      "Access-Control-Allow-Methods": "GET, POST, OPTIONS",
    };
    if (request.method === "OPTIONS") return void response.writeHead(204, cors).end();
    const json = (status: number, data: unknown) => response.writeHead(status, { ...cors, "Content-Type": "application/json" }).end(JSON.stringify(data));
    if (this.behaviour === "key") return void json(401, { error: "invalid token" });
    if (request.url === "/api/tags")
      return void json(200, {
        models: [
          { name: "qwen3.5:4b" },
          { name: "gpt-oss:120b-cloud" },
          { name: "big:latest", remote_host: "https://ollama.com" },
          { name: "nomic-embed-text:latest" },
        ],
      });
    if (request.url === "/v1/models") return void json(200, { data: [{ id: "qwen3.5-4b" }] });
    if (request.url === "/api/show") return void json(200, { model_info: { "qwen3.context_length": 40960 } });
    if (this.behaviour === "slow" || this.delay) await new Promise((resolve) => setTimeout(resolve, this.delay || 60_000));
    const sent = JSON.parse(body) as { messages: { content: string }[]; format?: Schema; response_format?: { json_schema: { schema: Schema } } };
    const schema = sent.format ?? sent.response_format!.json_schema.schema;
    const content = this.behaviour === "broken" ? "Sure! Here is what I found:" : answer(schema, JSON.parse(sent.messages[1]!.content) as Sent);
    if (request.url === "/api/chat")
      return void json(200, { message: { role: "assistant", content }, done: true, done_reason: this.behaviour === "cut" ? "length" : "stop", prompt_eval_count: 100, eval_count: 20 });
    return void json(200, { choices: [{ message: { content }, finish_reason: this.behaviour === "cut" ? "length" : "stop" }] });
  }
}

interface Schema {
  properties: Record<string, unknown>;
}
interface Sent {
  emails: { email?: number; n?: number; subject: string; text?: string }[];
}

function answer(schema: Schema, sent: Sent): string {
  const wanted = schema.properties;
  if ("answers" in wanted) return JSON.stringify({ answers: sent.emails.map((e) => ({ email: e.n, label: 1, sure: "high" })) });
  const checked = "checked" in wanted ? { checked: sent.emails.map((e) => e.email) } : {};
  if ("items" in wanted) return JSON.stringify({ items: sent.emails.map((e) => ({ email: e.email, text: `Look at: ${e.subject}`, due: null, unsure: false })), ...checked });
  return JSON.stringify({ body: `Hello,\n\nA draft from the model on this computer about "${sent.emails[0]!.subject}".\n\nBest` });
}
