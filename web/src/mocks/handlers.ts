import { http, HttpResponse, type RequestHandler } from "msw";
import { afterEach } from "vitest";
import type { AiHosted, ErrorCode, Run, ThreadResult } from "@/api/models";
import {
  buildDetail,
  buildInbox,
  buildPatch,
  createMockDb,
  makeRun,
  pipelineSteps,
  type MockDb,
} from "./fixtures";

/**
 * Default MSW handlers for component tests (owner: WP6). They answer like the real API, from a
 * small in-memory mailbox (`mockDb`) that writes change: confirm moves a thread to its base
 * label, archive and delete remove it, and so on. Tests add their own with `server.use(...)`.
 * The mailbox resets after every test.
 */
export let mockDb: MockDb = createMockDb();

export function resetMockDb(): void {
  mockDb = createMockDb();
}

afterEach(resetMockDb);

/** The standard error body. */
export function apiError(status: number, code: ErrorCode, message: string, headers?: Record<string, string>) {
  return HttpResponse.json({ error: { code, message } }, { status, headers });
}

interface ThreadIdsBody {
  thread_ids: string[];
}

function ok(threadId: string): ThreadResult {
  return { status: "ok", thread_id: threadId, thread: mockDb.threads.get(threadId)?.summary };
}

const groupable = () => new Set(mockDb.labels.filter((label) => label.groupable).map((label) => label.id));

function changes(results: ThreadResult[], changed: string[], removed: string[]) {
  return HttpResponse.json({ results, inbox_patch: buildPatch(mockDb, changed, removed) });
}

export const handlers: RequestHandler[] = [
  http.get("/api/health", () => HttpResponse.json({ ok: true })),
  http.get("/api/session", () => HttpResponse.json({ csrf_token: "test-csrf", mode: mockDb.mode, app_version: "test", mailbox_id: null, user: { email: "owner@example.com", is_owner: true, features: ["inbox", "fresh_start"], must_change_password: false, mailbox: "sample", has_password: true } })),
  http.get("/api/status", () => HttpResponse.json(mockDb.status)),
  http.get("/api/help/config", () => HttpResponse.json({ enabled: false })),
  http.get("/api/gmail/connection", () => HttpResponse.json({ available: false, state: "not_connected", address: null, connected_at: null })),
  http.post("/api/login", () => new HttpResponse(null, { status: 204 })),
  http.get("/api/public-config", () => HttpResponse.json({ signups_open: false, google_sign_in: false, turnstile_site_key: null })),
  http.post("/api/logout", () => new HttpResponse(null, { status: 204 })),

  http.get("/api/inbox", () => HttpResponse.json(buildInbox(mockDb))),
  http.post("/api/sync", () => HttpResponse.json(buildInbox(mockDb))),
  http.get("/api/threads/:id", ({ params }) => {
    const detail = buildDetail(mockDb, String(params.id));
    return detail ? HttpResponse.json(detail) : apiError(404, "not_found", "No such thread.");
  }),

  http.post("/api/threads/archive", async ({ request }) => {
    const { thread_ids } = (await request.json()) as ThreadIdsBody;
    for (const id of thread_ids) mockDb.threads.delete(id);
    return changes(thread_ids.map((id) => ({ status: "ok", thread_id: id })), [], thread_ids);
  }),
  http.post("/api/threads/trash", async ({ request }) => {
    const { thread_ids } = (await request.json()) as ThreadIdsBody;
    for (const id of thread_ids) mockDb.threads.delete(id);
    return changes(thread_ids.map((id) => ({ status: "ok", thread_id: id })), [], thread_ids);
  }),
  http.post("/api/threads/confirm", async ({ request }) => {
    const { items } = (await request.json()) as { items: { thread_id: string; ai_label_id: string }[] };
    const results: ThreadResult[] = [];
    for (const item of items) {
      const entry = mockDb.threads.get(item.thread_id);
      const ai = mockDb.labels.find((label) => label.id === item.ai_label_id);
      const base = mockDb.labels.find((label) => ai && !label.is_ai && label.name === ai.base_name);
      if (!entry || !ai || !base || !entry.summary.label_ids.includes(ai.id)) {
        results.push({ status: "not_applicable", thread_id: item.thread_id });
        continue;
      }
      entry.summary.label_ids = [...entry.summary.label_ids.filter((id) => id !== ai.id), base.id];
      results.push(ok(item.thread_id));
    }
    return changes(results, items.map((item) => item.thread_id), []);
  }),
  http.post("/api/threads/labels", async ({ request }) => {
    const body = (await request.json()) as ThreadIdsBody & { add: string[]; remove: string[] };
    for (const id of body.thread_ids) {
      const entry = mockDb.threads.get(id);
      if (entry) entry.summary.label_ids = [...new Set([...entry.summary.label_ids.filter((l) => !body.remove.includes(l)), ...body.add])];
    }
    return changes(body.thread_ids.map(ok), body.thread_ids, []);
  }),
  http.post("/api/threads/move", async ({ request }) => {
    const body = (await request.json()) as ThreadIdsBody & { label_id: string | null };
    const groups = groupable();
    for (const id of body.thread_ids) {
      const entry = mockDb.threads.get(id);
      if (entry) entry.summary.label_ids = [...entry.summary.label_ids.filter((l) => !groups.has(l)), ...(body.label_id ? [body.label_id] : [])];
    }
    return changes(body.thread_ids.map(ok), body.thread_ids, []);
  }),
  http.post("/api/threads/:id/reply", ({ params }) =>
    HttpResponse.json({ status: "sent", message_id: "sent-1", thread: mockDb.threads.get(String(params.id))?.summary ?? null }),
  ),
  http.post("/api/threads/:id/forward", ({ params }) =>
    HttpResponse.json({ status: "sent", message_id: "sent-2", thread: mockDb.threads.get(String(params.id))?.summary ?? null }),
  ),

  http.get("/api/labels", () => HttpResponse.json(mockDb.labels)),
  http.post("/api/labels", async ({ request }) => {
    const { name } = (await request.json()) as { name: string };
    const label = { id: `Label_${name}`, name, is_ai: false, base_name: name, groupable: true };
    mockDb.labels.push(label);
    return HttpResponse.json(label, { status: 201 });
  }),

  http.get("/api/skill-library", () => HttpResponse.json({ skills: [], can_run: false, ai_service: null, ai_passes_on: false, ai: "none" })),
  http.get("/api/ai", () => HttpResponse.json({ can_connect: false, mode: "none", provider: null, mail: "owner", providers: [], connections: [] })),
  http.get("/api/actions", () => HttpResponse.json(mockDb.actions)),
  http.post("/api/actions/:id/run", async ({ params, request }) => {
    const body = (await request.json()) as ThreadIdsBody;
    const run = makeRun({ id: `run_${mockDb.runs.length + 1}`, action_id: String(params.id), thread_ids: body.thread_ids });
    mockDb.runs.push(run);
    return HttpResponse.json({ runs: [run], archived: [], inbox_patch: buildPatch(mockDb, [], []), remaining: 0 }, { status: 202 });
  }),
  http.post("/api/classify-all", () => {
    const uncategorized = buildInbox(mockDb).sections[0]?.thread_ids ?? [];
    if (uncategorized.length === 0) return HttpResponse.json({ runs: [], archived: [], inbox_patch: buildPatch(mockDb, [], []), remaining: 0 }, { status: 202 });
    const run = makeRun({ id: `run_${mockDb.runs.length + 1}`, thread_ids: uncategorized });
    mockDb.runs.push(run);
    return HttpResponse.json({ runs: [run], archived: [], inbox_patch: buildPatch(mockDb, [], []), remaining: 0 }, { status: 202 });
  }),
  http.get("/api/runs", ({ request }) => {
    const activeOnly = new URL(request.url).searchParams.get("active") === "true";
    const done = new Set(["completed", "failed", "unknown", "cancelled"]);
    return HttpResponse.json(mockDb.runs.filter((run: Run) => !activeOnly || !done.has(run.status)));
  }),
  http.get("/api/runs/:id", ({ params }) => {
    const run = mockDb.runs.find((candidate) => candidate.id === params.id);
    return run ? HttpResponse.json(run) : apiError(404, "not_found", "No such run.");
  }),
  http.post("/api/runs/:id/cancel", ({ params }) => {
    const run = mockDb.runs.find((candidate) => candidate.id === params.id);
    if (!run) return apiError(404, "not_found", "No such run.");
    run.status = "cancelled";
    return HttpResponse.json(run);
  }),
  http.get("/api/pipeline-steps", () => HttpResponse.json(pipelineSteps())),
  http.get("/api/skills", () => HttpResponse.json({ skills: [], refreshed_at: null })),
  http.get("/api/ai/hosted", () =>
    HttpResponse.json({
      available: false,
      unavailable_reason: "Not available yet: this Winnowbox has no AI model set up for its hosted AI.",
      on: false,
      needs_agreement: false,
      version: "test",
      statement: "Turning this on sends your emails to our model provider.",
      agreed_at: null,
      model: "openai/gpt-oss-20b:deepinfra",
      model_company: "DeepInfra",
      reader: "built_in",
      recipients: [],
      mail: "owner",
      unlimited: true,
      daily_limit_micro_usd: 10_000_000,
      used_micro_usd: 0,
      everyone_used_up: false,
      typical_action_micro_usd: 270,
      typical_action_emails: 10,
      typical_action_email_chars: 2000,
      actions_per_day: 37037,
      actions_left: 37037,
      resets_at: "2026-12-16T00:00:00Z",
    } satisfies AiHosted),
  ),
  http.get("/api/settings", () =>
    HttpResponse.json({ label_order: ["news", "job-hunt"], non_group_prefixes: ["priority:"], non_group_names: [], ai_prefix: "?", row_buttons: 5, runner_max_fires_per_hour: 600, runner_max_concurrent_runs: 5, keep_mail_on_server: false, help_assistant: true }),
  ),
  http.get("/api/classification", () =>
    HttpResponse.json({
      version: 1,
      skill_synced_version: 1,
      general: "",
      categories: [],
      archive_done: true,
      allow_new_labels: false,
      preview: "",
    }),
  ),
];
