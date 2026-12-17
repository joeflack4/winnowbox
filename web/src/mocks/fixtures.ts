import type {
  Action,
  Inbox,
  InboxPatch,
  Label,
  PipelineStep,
  Run,
  Section,
  Status,
  ThreadDetail,
  ThreadSummary,
} from "@/api/models";

/**
 * Made-up mail for the MSW handlers and for tests. Everything uses example.com and invented
 * names. `createMockDb()` returns a small in-memory mailbox that the handlers change, so a mocked
 * Confirm really moves a thread from `?news` to `news`.
 */

export const LABEL = {
  news: "Label_news",
  aiNews: "Label_ai_news",
  job: "Label_job",
  aiJob: "Label_ai_job",
  priorityHigh: "Label_priority_high",
} as const;

export const THREAD = {
  planning: "thread-planning",
  invoice: "thread-invoice",
  lunch: "thread-lunch",
  digest: "thread-digest",
  release: "thread-release",
  roundup: "thread-roundup",
  opening: "thread-opening",
  staff: "thread-staff",
} as const;

const uuid = (n: number) => `00000000-0000-4000-8000-${String(n).padStart(12, "0")}`;

export const ACTION_ID = {
  confirm: uuid(1),
  classify: uuid(2),
  apply: uuid(3),
  classifyAll: uuid(4),
  archive: uuid(5),
  trash: uuid(6),
  listPostings: uuid(7),
  organize: uuid(8),
  reply: uuid(9),
  forward: uuid(10),
} as const;

type Seed = Pick<Action, "key" | "label" | "icon" | "kind" | "handler" | "skill" | "locked" | "forced" | "visibility">;

const SEED: [string, Seed][] = [
  [ACTION_ID.confirm, { key: "confirm-classification", label: "Confirm classification", icon: "check-check", kind: "builtin", handler: "confirm_classification", skill: null, locked: true, forced: true, visibility: { type: "ai" } }],
  [ACTION_ID.classify, { key: "classify", label: "Classify", icon: "sparkles", kind: "skill", handler: "classify", skill: "classify-emails", locked: true, forced: true, visibility: { type: "uncategorized" } }],
  [ACTION_ID.apply, { key: "apply-to-jobs", label: "Apply to jobs", icon: "briefcase", kind: "skill", handler: "apply_to_jobs", skill: "apply-to-jobs-in-email", locked: true, forced: true, visibility: { type: "label_prefix", prefix: "job" } }],
  [ACTION_ID.classifyAll, { key: "classify-all", label: "Classify all", icon: "wand-sparkles", kind: "skill", handler: "classify_all", skill: "classify-all-emails", locked: true, forced: true, visibility: { type: "top_bar" } }],
  [ACTION_ID.archive, { key: "archive", label: "Archive", icon: "archive", kind: "builtin", handler: "archive", skill: null, locked: true, forced: false, visibility: { type: "all" } }],
  [ACTION_ID.trash, { key: "trash", label: "Delete", icon: "trash-2", kind: "builtin", handler: "trash", skill: null, locked: true, forced: false, visibility: { type: "all" } }],
  [ACTION_ID.listPostings, { key: "list-job-postings", label: "List job postings", icon: "list-ordered", kind: "skill", handler: null, skill: "list-job-postings-from-email", locked: false, forced: false, visibility: { type: "label_prefix", prefix: "job" } }],
  [ACTION_ID.organize, { key: "organize-hierarchy", label: "Organize hierarchy", icon: "list-tree", kind: "skill", handler: "organize_hierarchy", skill: "personal-skills:organize-hierarchy", locked: true, forced: false, visibility: { type: "all" } }],
  [ACTION_ID.reply, { key: "reply", label: "Reply", icon: "reply", kind: "builtin", handler: "reply", skill: null, locked: true, forced: false, visibility: { type: "all" } }],
  [ACTION_ID.forward, { key: "forward", label: "Forward", icon: "forward", kind: "builtin", handler: "forward", skill: null, locked: true, forced: false, visibility: { type: "all" } }],
];

/** The seeded actions, in the server's order (forced first, then the owner's). */
export function seededActions(): Action[] {
  return SEED.map(([id, seed], index) => ({ id, ...seed, extra_prompt: "", input_mode: "last_message", draft: false, position: index }));
}

export function baseLabels(): Label[] {
  return [
    { id: LABEL.news, name: "news", is_ai: false, base_name: "news", groupable: true },
    { id: LABEL.aiNews, name: "?news", is_ai: true, base_name: "news", groupable: true },
    { id: LABEL.job, name: "job-hunt", is_ai: false, base_name: "job-hunt", groupable: true },
    { id: LABEL.aiJob, name: "?job-hunt", is_ai: true, base_name: "job-hunt", groupable: true },
    { id: LABEL.priorityHigh, name: "priority:high", is_ai: false, base_name: "priority:high", groupable: false },
  ];
}

interface MockThread {
  summary: ThreadSummary;
  detail: Pick<ThreadDetail, "messages" | "reply_defaults" | "known_postings">;
}

function thread(id: string, subject: string, sender: string, labelIds: string[], chips: string[] = [], extra: Partial<ThreadSummary> = {}): MockThread {
  const summary: ThreadSummary = {
    id,
    subject,
    sender,
    last_date: "2026-12-14T15:30:00Z",
    label_ids: labelIds,
    chips,
    organize_stage: "run",
    ...extra,
  };
  return {
    summary,
    detail: {
      messages: [
        {
          id: `${id}-m1`,
          from: sender,
          to: ["owner@example.com"],
          cc: [],
          date: "2026-12-14T15:30:00Z",
          from_owner: false,
          text: `Hello from ${sender}.\nThis is a made-up message.`,
          quoted_text: "",
        },
      ],
      reply_defaults: { to: [`${sender.toLowerCase().replace(/\W+/g, ".")}@example.com`], cc: [], subject: `Re: ${subject}` },
      known_postings: null,
    },
  };
}

export interface MockDb {
  labels: Label[];
  actions: Action[];
  threads: Map<string, MockThread>;
  runs: Run[];
  status: Status;
  mode: { gmail: "demo" | "real"; runner: "demo" | "disabled" | "routine" | "local" };
  syncedAt: string;
}

export function createMockDb(): MockDb {
  const threads = new Map<string, MockThread>(
    [
      thread(THREAD.planning, "Quarterly planning notes", "Maya Chen", [LABEL.priorityHigh], ["priority:high"]),
      thread(THREAD.invoice, "Invoice 2041 is ready", "Billing Team", []),
      // The owner answered last: the row shows the other person, not the owner's own name.
      thread(THREAD.lunch, "Lunch on Friday?", "Demo Owner <owner@example.com>", [], [], {
        organize_stage: "copy",
        organize_text: "Lunch\n  Friday\n    Noon",
        sender_kind: "you_and",
        counterpart: "Sam Ortiz <sam@example.com>",
      }),
      thread(THREAD.digest, "Weekly digest: tooling", "Dev Weekly", [LABEL.news]),
      thread(THREAD.release, "New release: v4 is out", "Release Bot", [LABEL.news]),
      thread(THREAD.roundup, "Industry roundup", "The Brief", [LABEL.aiNews]),
      thread(THREAD.opening, "Senior engineer opening at Foxglove", "Talent Team", [LABEL.aiJob]),
      thread(THREAD.staff, "Staff role, remote", "Recruiting", [LABEL.job]),
    ].map((item) => [item.summary.id, item]),
  );
  return {
    labels: baseLabels(),
    actions: seededActions(),
    threads,
    runs: [],
    status: {
      gmail: { state: "demo" },
      runner: { state: "demo", delivery: "callback" },
      sync: { synced_at: "2026-12-16T12:00:00Z", complete: true },
    },
    mode: { gmail: "demo", runner: "demo" },
    syncedAt: "2026-12-16T12:00:00Z",
  };
}

const startsWithJob = (name: string) => name.toLowerCase().startsWith("job");

function actionIdsFor(db: MockDb, kind: Section["kind"], baseName: string | null): string[] {
  const byKey = (key: string) => db.actions.find((action) => action.key === key)?.id;
  const jobs = baseName !== null && startsWithJob(baseName);
  const ids: (string | undefined)[] = [
    kind === "uncategorized" ? byKey("classify") : kind === "ai" ? byKey("confirm-classification") : jobs ? byKey("apply-to-jobs") : undefined,
    byKey("archive"),
    byKey("trash"),
    jobs ? byKey("list-job-postings") : undefined,
    byKey("organize-hierarchy"),
    byKey("reply"),
    byKey("forward"),
  ];
  return ids.filter((id): id is string => Boolean(id));
}

/** Group threads into sections the way the server does (guide 9.1), simplified. */
export function buildSections(db: MockDb): Section[] {
  const groupable = new Set(db.labels.filter((label) => label.groupable).map((label) => label.id));
  const all = [...db.threads.values()].map((item) => item.summary);
  const sections: Section[] = [
    {
      key: "uncategorized",
      kind: "uncategorized",
      label_id: null,
      title: "Uncategorized",
      thread_ids: all.filter((item) => !item.label_ids.some((id) => groupable.has(id))).map((item) => item.id),
      action_ids: actionIdsFor(db, "uncategorized", null),
    },
  ];
  const bases = db.labels.filter((label) => label.groupable && !label.is_ai).sort((a, b) => a.name.localeCompare(b.name));
  for (const base of bases) {
    const ai = db.labels.find((label) => label.is_ai && label.base_name === base.name);
    for (const label of [base, ai]) {
      if (!label) continue;
      const ids = all.filter((item) => item.label_ids.includes(label.id)).map((item) => item.id);
      if (ids.length === 0) continue;
      sections.push({
        key: label.id,
        kind: label.is_ai ? "ai" : "base",
        label_id: label.id,
        title: label.name,
        thread_ids: ids,
        action_ids: actionIdsFor(db, label.is_ai ? "ai" : "base", label.base_name),
      });
    }
  }
  return sections;
}

export function buildInbox(db: MockDb): Inbox {
  return {
    synced_at: db.syncedAt,
    complete: true,
    labels: db.labels,
    sections: buildSections(db),
    threads: Object.fromEntries([...db.threads].map(([id, item]) => [id, item.summary])),
    active_runs: db.runs
      .filter((run) => ["queued", "firing", "running", "applying", "needs_input"].includes(run.status))
      .map(({ id, action_id, kind, status, thread_ids, session_url }) => ({ id, action_id, kind, status, thread_ids, session_url })),
  };
}

export function buildPatch(db: MockDb, changed: readonly string[], removed: readonly string[]): InboxPatch {
  return {
    labels: db.labels,
    sections: buildSections(db),
    threads: Object.fromEntries(changed.flatMap((id) => (db.threads.get(id) ? [[id, db.threads.get(id)!.summary]] : []))),
    removed_thread_ids: [...removed],
  };
}

export function buildDetail(db: MockDb, id: string): ThreadDetail | null {
  const item = db.threads.get(id);
  return item ? { ...item.summary, ...item.detail } : null;
}

export function pipelineSteps(): PipelineStep[] {
  return [
    { position: 1, key: "resume", label: "Tailored resume, cover letter and fit analysis", skill: "job-fit-analysis" },
    { position: 2, key: "demo-plans", label: "Demo plans", skill: "job-hunt-demo-project-plans" },
    { position: 3, key: "build-demos", label: "Build the demos", skill: "implement-job-hunt-demos" },
  ];
}

export function makeRun(overrides: Partial<Run> = {}): Run {
  return {
    id: "run_01",
    action_id: ACTION_ID.classify,
    kind: "skill",
    status: "running",
    thread_ids: [THREAD.invoice],
    session_url: "https://claude.ai/code/session_example",
    skill: "classify-emails",
    question: null,
    postings: null,
    outcome: null,
    error: null,
    created_at: "2026-12-16T12:00:00Z",
    updated_at: "2026-12-16T12:00:00Z",
    finished_at: null,
    ...overrides,
  };
}
