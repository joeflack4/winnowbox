import { QueryClient } from "@tanstack/react-query";
import { beforeEach, describe, expect, it } from "vitest";
import { buildInbox, buildPatch, createMockDb, LABEL, THREAD } from "@/mocks/fixtures";
import { addActiveRuns, applyInboxPatch, mergeFetchedInbox, nextSeq, setActiveRuns } from "./inbox-cache";
import { queryKeys } from "./keys";
import type { Inbox, InboxPatch } from "./models";

let client: QueryClient;
let inbox: Inbox;

beforeEach(() => {
  client = new QueryClient();
  inbox = buildInbox(createMockDb());
  client.setQueryData(queryKeys.inbox, mergeFetchedInbox(client, inbox, nextSeq()));
});

const current = () => client.getQueryData<Inbox>(queryKeys.inbox)!;

function patchMoving(threadId: string, labelIds: string[], sectionTitle: string): InboxPatch {
  const thread = { ...inbox.threads[threadId]!, label_ids: labelIds };
  return {
    labels: inbox.labels,
    sections: inbox.sections.map((section) => ({ ...section, title: sectionTitle })),
    threads: { [threadId]: thread },
    removed_thread_ids: [],
  };
}

describe("applyInboxPatch", () => {
  it("upserts threads, removes threads and replaces labels and sections whole", () => {
    const seq = nextSeq();
    const db = createMockDb();
    db.threads.delete(THREAD.invoice);
    db.threads.get(THREAD.roundup)!.summary.label_ids = [LABEL.news];
    applyInboxPatch(client, buildPatch(db, [THREAD.roundup], [THREAD.invoice]), seq);
    expect(current().threads[THREAD.invoice]).toBeUndefined();
    expect(current().threads[THREAD.roundup]?.label_ids).toEqual([LABEL.news]);
    expect(current().sections.find((s) => s.key === "uncategorized")?.thread_ids).not.toContain(THREAD.invoice);
  });

  it("ignores an older answer that arrives after a newer one", () => {
    const older = nextSeq();
    const newer = nextSeq();
    applyInboxPatch(client, patchMoving(THREAD.invoice, [LABEL.news], "NEWER"), newer);
    applyInboxPatch(client, patchMoving(THREAD.invoice, [LABEL.job], "OLDER"), older);
    expect(current().threads[THREAD.invoice]?.label_ids).toEqual([LABEL.news]);
    expect(current().sections[0]?.title).toBe("NEWER");
  });

  it("applies an older answer for a thread the newer one did not touch", () => {
    const older = nextSeq();
    const newer = nextSeq();
    applyInboxPatch(client, patchMoving(THREAD.invoice, [LABEL.news], "NEWER"), newer);
    applyInboxPatch(client, patchMoving(THREAD.lunch, [LABEL.job], "OLDER"), older);
    expect(current().threads[THREAD.lunch]?.label_ids).toEqual([LABEL.job]);
    expect(current().sections[0]?.title).toBe("NEWER");
  });

  it("does not bring back a thread that a newer answer removed", () => {
    const older = nextSeq();
    const newer = nextSeq();
    applyInboxPatch(client, { labels: inbox.labels, sections: inbox.sections, threads: {}, removed_thread_ids: [THREAD.invoice] }, newer);
    applyInboxPatch(client, patchMoving(THREAD.invoice, [LABEL.news], "OLDER"), older);
    expect(current().threads[THREAD.invoice]).toBeUndefined();
  });

  it("does nothing before the inbox has loaded", () => {
    const empty = new QueryClient();
    applyInboxPatch(empty, patchMoving(THREAD.invoice, [], "x"), nextSeq());
    expect(empty.getQueryData(queryKeys.inbox)).toBeUndefined();
  });
});

describe("mergeFetchedInbox", () => {
  it("drops an older load when a newer answer was already applied", () => {
    const older = nextSeq();
    applyInboxPatch(client, patchMoving(THREAD.invoice, [LABEL.news], "NEWER"), nextSeq());
    const merged = mergeFetchedInbox(client, inbox, older);
    expect(merged).toBe(current());
  });

  it("lets a load that started after a write replace the data", () => {
    applyInboxPatch(client, patchMoving(THREAD.invoice, [LABEL.news], "NEWER"), nextSeq());
    const later = mergeFetchedInbox(client, inbox, nextSeq());
    expect(later.threads[THREAD.invoice]?.label_ids).toEqual([]);
  });

  it("keeps a thread a newer write changed when an older load brings the old copy", () => {
    const load = nextSeq();
    const write = nextSeq();
    // the write answer arrives first, then the older load
    client.setQueryData(queryKeys.inbox, mergeFetchedInbox(client, inbox, nextSeq()));
    applyInboxPatch(client, patchMoving(THREAD.invoice, [LABEL.news], "NEWER"), write + 100);
    const merged = mergeFetchedInbox(client, inbox, load);
    expect(merged.threads[THREAD.invoice]?.label_ids).toEqual([LABEL.news]);
  });
});

describe("active runs", () => {
  const run = { id: "r1", action_id: null, kind: "skill" as const, status: "running" as const, thread_ids: [THREAD.invoice], session_url: null };

  it("adds started runs once and ignores finished ones", () => {
    const full = { ...run, skill: null, question: null, postings: null, outcome: null, error: null, created_at: "", updated_at: "", finished_at: null };
    addActiveRuns(client, [full, full, { ...full, id: "r2", status: "completed" }]);
    expect(current().active_runs.map((r) => r.id)).toEqual(["r1"]);
  });

  it("replaces the list with a poll result", () => {
    setActiveRuns(client, [run]);
    setActiveRuns(client, []);
    expect(current().active_runs).toEqual([]);
  });
});
