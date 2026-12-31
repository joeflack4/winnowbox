import { http, HttpResponse } from "msw";
import type { Action, ActionInput, ActionPatch, Classification, ClassificationInput, ErrorCode, Run, Settings, SettingsPatch, SkillList } from "@/api/models";
import { makeRun } from "@/mocks/fixtures";
import { apiError, mockDb } from "@/mocks/handlers";
import { server } from "@/mocks/server";

/** A request the mock server saw. */
export interface Call {
  method: string;
  path: string;
  body: unknown;
}

export interface FailureSpec {
  status: number;
  code: ErrorCode;
  message: string;
}

/** What the WP8 pages' tests can read and change. */
export interface PageMocks {
  settings: Settings;
  classification: Classification;
  skills: SkillList;
  calls: Call[];
  /** The next request to `"METHOD /path"` fails once with this error. */
  fail: Map<string, FailureSpec>;
  /** While set, every write waits for it before answering. Tests use it to look at the "saving" state. */
  gate: Promise<void> | null;
  /** Runs the next refresh or send answers with. */
  nextRun: Run;
}

const previewOf = (data: ClassificationInput, version: number) => `Rules v${version}\n${data.general}\n${data.categories.map((c) => `- ${c.label}: ${c.description}`).join("\n")}`;

/**
 * Stateful handlers for settings, classification, skills and action writes (the shared handlers
 * only read). Call in a test's `beforeEach`. Settings, rules and skills live in the returned object;
 * actions and labels use the shared `mockDb`.
 */
export function installPageMocks(): PageMocks {
  const state: PageMocks = {
    settings: { label_order: ["news", "job-hunt"], non_group_prefixes: ["priority:"], non_group_names: [], ai_prefix: "?", row_buttons: 5, runner_max_fires_per_hour: 600, runner_max_concurrent_runs: 5, keep_mail_on_server: false, help_assistant: true },
    classification: {
      version: 3,
      skill_synced_version: 3,
      general: "Be strict.",
      categories: [{ label: "news", description: "Newsletters and digests", keywords: ["digest", "weekly"], examples: ["Weekly digest: tooling"] }],
      archive_done: true,
      allow_new_labels: false,
      preview: "",
    },
    skills: {
      skills: [
        { name: "classify-emails", description: "Sort mail into labels", source: "seed" },
        { name: "update-workflowy", description: "Push notes to WorkFlowy", source: "runner" },
      ],
      refreshed_at: "2026-12-15T10:00:00Z",
    },
    calls: [],
    gate: null,
    fail: new Map(),
    nextRun: makeRun({ id: "run_next", action_id: null, kind: "list_skills", skill: null, thread_ids: [], status: "running" }),
  };
  state.classification.preview = previewOf(state.classification, state.classification.version);

  const failure = (method: string, path: string) => {
    const key = `${method} ${path}`;
    const spec = state.fail.get(key);
    state.fail.delete(key);
    return spec ? apiError(spec.status, spec.code, spec.message) : null;
  };
  const record = async (request: Request): Promise<unknown> => {
    const text = await request.clone().text();
    const body = text ? (JSON.parse(text) as unknown) : undefined;
    state.calls.push({ method: request.method, path: new URL(request.url).pathname, body });
    if (state.gate) await state.gate;
    return body;
  };
  const nonForcedIds = () => mockDb.actions.filter((action) => !action.forced).map((action) => action.id);

  server.use(
    http.get("/api/settings", () => HttpResponse.json(state.settings)),
    http.patch("/api/settings", async ({ request }) => {
      const patch = (await record(request)) as SettingsPatch;
      const failed = failure("PATCH", "/api/settings");
      if (failed) return failed;
      state.settings = { ...state.settings, ...patch };
      return HttpResponse.json(state.settings);
    }),
    http.get("/api/classification", () => HttpResponse.json(state.classification)),
    http.put("/api/classification", async ({ request }) => {
      const body = (await record(request)) as ClassificationInput;
      const failed = failure("PUT", "/api/classification");
      if (failed) return failed;
      const version = state.classification.version + 1;
      state.classification = { ...state.classification, ...body, version, preview: previewOf(body, version) };
      return HttpResponse.json(state.classification);
    }),
    http.post("/api/classification/send-to-claude", async ({ request }) => {
      await record(request);
      const failed = failure("POST", "/api/classification/send-to-claude");
      if (failed) return failed;
      mockDb.runs.push(state.nextRun);
      return HttpResponse.json(state.nextRun, { status: 202 });
    }),
    http.post("/api/classification/mark-synced", async ({ request }) => {
      await record(request);
      const failed = failure("POST", "/api/classification/mark-synced");
      if (failed) return failed;
      state.classification = { ...state.classification, skill_synced_version: state.classification.version };
      return HttpResponse.json(state.classification);
    }),
    http.get("/api/skills", () => HttpResponse.json(state.skills)),
    http.post("/api/skills/refresh", async ({ request }) => {
      await record(request);
      const failed = failure("POST", "/api/skills/refresh");
      if (failed) return failed;
      mockDb.runs.push(state.nextRun);
      return HttpResponse.json(state.nextRun, { status: 202 });
    }),

    http.post("/api/actions", async ({ request }) => {
      const body = (await record(request)) as ActionInput;
      const failed = failure("POST", "/api/actions");
      if (failed) return failed;
      const action: Action = {
        id: `00000000-0000-4000-8000-0000000000${String(50 + mockDb.actions.length)}`,
        key: null,
        kind: "skill",
        handler: null,
        locked: false,
        forced: false,
        position: mockDb.actions.length,
        per_call_limit: 50,
        ...body,
        together: body.together ?? true,
      };
      mockDb.actions.push(action);
      return HttpResponse.json(action, { status: 201 });
    }),
    http.patch("/api/actions/:id", async ({ params, request }) => {
      const patch = (await record(request)) as ActionPatch;
      const failed = failure("PATCH", `/api/actions/${String(params.id)}`);
      if (failed) return failed;
      const index = mockDb.actions.findIndex((action) => action.id === params.id);
      const action = mockDb.actions[index];
      if (!action) return apiError(404, "not_found", "No such action.");
      if (action.locked) return apiError(403, "action_locked", "Built in actions can't be changed.");
      const next = { ...action, ...patch } as Action;
      if (!next.draft && !next.skill) return apiError(422, "validation_error", "A skill is needed to publish.");
      mockDb.actions[index] = next;
      return HttpResponse.json(next);
    }),
    http.delete("/api/actions/:id", async ({ params, request }) => {
      await record(request);
      const failed = failure("DELETE", `/api/actions/${String(params.id)}`);
      if (failed) return failed;
      const action = mockDb.actions.find((candidate) => candidate.id === params.id);
      if (!action) return apiError(404, "not_found", "No such action.");
      if (action.locked) return apiError(403, "action_locked", "Built in actions can't be deleted.");
      mockDb.actions = mockDb.actions.filter((candidate) => candidate.id !== params.id);
      return new HttpResponse(null, { status: 204 });
    }),
    http.put("/api/actions/order", async ({ request }) => {
      const { ids } = (await record(request)) as { ids: string[] };
      const failed = failure("PUT", "/api/actions/order");
      if (failed) return failed;
      const expected = nonForcedIds();
      if (ids.length !== expected.length || !expected.every((id) => ids.includes(id))) return apiError(422, "validation_error", "Wrong set of IDs.");
      const forced = mockDb.actions.filter((action) => action.forced);
      const owned = ids.map((id, index) => ({ ...(mockDb.actions.find((action) => action.id === id) as Action), position: forced.length + index }));
      mockDb.actions = [...forced, ...owned];
      return HttpResponse.json(mockDb.actions);
    }),

    http.patch("/api/labels/:id", async ({ params, request }) => {
      const { name } = (await record(request)) as { name: string };
      const failed = failure("PATCH", `/api/labels/${String(params.id)}`);
      if (failed) return failed;
      const label = mockDb.labels.find((candidate) => candidate.id === params.id);
      if (!label) return apiError(404, "not_found", "No such label.");
      label.name = name;
      label.base_name = name;
      return HttpResponse.json(label);
    }),
    http.delete("/api/labels/:id", async ({ params, request }) => {
      await record(request);
      const failed = failure("DELETE", `/api/labels/${String(params.id)}`);
      if (failed) return failed;
      mockDb.labels = mockDb.labels.filter((label) => label.id !== params.id);
      return new HttpResponse(null, { status: 204 });
    }),
  );
  return state;
}
