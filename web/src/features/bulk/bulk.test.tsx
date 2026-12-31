import { act, screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { http, HttpResponse } from "msw";
import { axe } from "vitest-axe";
import { beforeAll, describe, expect, it, vi } from "vitest";
import type { BulkSelectionItem } from "@/features/inbox/slots";
import { ACTION_ID, LABEL, THREAD, buildInbox } from "@/mocks/fixtures";
import { apiError, mockDb } from "@/mocks/handlers";
import { server } from "@/mocks/server";
import { installDomPolyfills, renderWithApp } from "@/mocks/test-utils";
import { BulkBar } from "./BulkBar";
import { aiPrefixOf, bulkActionItems, newLabelProblem } from "./selection-rules";

beforeAll(installDomPolyfills);

const U = "uncategorized";
const item = (threadId: string, sectionKey: string): BulkSelectionItem => ({ threadId, sectionKey });

interface Recorded {
  path: string;
  key: string | null;
  body: Record<string, unknown>;
}

/** Record every state-changing request that reaches the server, in order. */
function record(): Recorded[] {
  const seen: Recorded[] = [];
  server.events.on("request:start", async ({ request }) => {
    if (request.method === "GET") return;
    seen.push({ path: new URL(request.url).pathname, key: request.headers.get("Idempotency-Key"), body: (await request.clone().json()) as Record<string, unknown> });
  });
  return seen;
}

function setup(items: BulkSelectionItem[], { runnerReady = true }: { runnerReady?: boolean } = {}) {
  const inbox = buildInbox(mockDb);
  const onClear = vi.fn();
  const onRetain = vi.fn();
  const requests = record();
  const view = renderWithApp(
    <BulkBar
      items={items}
      sections={inbox.sections}
      labels={inbox.labels}
      actions={mockDb.actions}
      threads={inbox.threads}
      runnerReady={runnerReady}
      onClear={onClear}
      onRetain={onRetain}
    />,
  );
  return { ...view, onClear, onRetain, requests };
}

const bar = () => screen.getByRole("region", { name: "Bulk actions" });
const button = (name: string | RegExp) => within(bar()).getByRole("button", { name });
/** The menu items that can be used (the others are listed off, with a reason). */
const usableItems = () => screen.getAllByRole("menuitem").filter((entry) => !entry.hasAttribute("data-disabled")).map((entry) => entry.textContent);

async function openMenu(user: ReturnType<typeof userEvent.setup>, name: string | RegExp) {
  await user.click(button(name));
  await screen.findByRole("menu");
}

describe("count and buttons", () => {
  it("counts distinct threads, shows the buttons and clears", async () => {
    const user = userEvent.setup();
    const { onClear } = setup([item(THREAD.invoice, U), item(THREAD.lunch, U), item(THREAD.invoice, LABEL.news)]);
    expect(within(bar()).getByText("2 selected")).toBeInTheDocument();
    const names = within(bar()).getAllByRole("button").map((b) => b.textContent?.trim());
    expect(names).toEqual(["Move to group", "Label", "Archive", "Ignore", "Actions", "Delete", "Clear"]); // Delete last, then Clear
    for (const name of ["Move to group", "Label", "Archive", "Actions", "Delete", "Clear"]) expect(button(new RegExp(`^${name}`))).toBeEnabled();
    await user.click(button("Clear"));
    expect(onClear).toHaveBeenCalledTimes(1);
  });

  it("sends each distinct thread once", async () => {
    const user = userEvent.setup();
    const { requests } = setup([item(THREAD.invoice, U), item(THREAD.invoice, LABEL.news)]);
    await user.click(button("Archive"));
    await waitFor(() => expect(requests).toHaveLength(1));
    expect(requests[0]!.body).toEqual({ thread_ids: [THREAD.invoice] });
  });
});

describe("move to group and label", () => {
  it("moves the selection to a group: Uncategorized and the groupable, non-AI labels are offered", async () => {
    const user = userEvent.setup();
    const { requests, onClear } = setup([item(THREAD.invoice, U), item(THREAD.lunch, U)]);
    await openMenu(user, /^Move to group/);
    expect(screen.getAllByRole("menuitemcheckbox").map((entry) => entry.textContent)).toEqual(["Uncategorized", "job-hunt", "news"]);
    await user.click(screen.getByRole("menuitemcheckbox", { name: "news" }));
    await waitFor(() => expect(onClear).toHaveBeenCalled());
    expect(requests).toHaveLength(1);
    expect(requests[0]).toMatchObject({ path: "/api/threads/move", body: { thread_ids: [THREAD.invoice, THREAD.lunch], label_id: LABEL.news } });
    expect(await screen.findByText("Moved 2 emails to news")).toBeInTheDocument();
  });

  it("moves the selection to Uncategorized with a null label", async () => {
    const user = userEvent.setup();
    const { requests, onClear } = setup([item(THREAD.digest, LABEL.news)]);
    await openMenu(user, /^Move to group/);
    await user.click(screen.getByRole("menuitemcheckbox", { name: "Uncategorized" }));
    await waitFor(() => expect(onClear).toHaveBeenCalled());
    expect(requests[0]).toMatchObject({ path: "/api/threads/move", body: { thread_ids: [THREAD.digest], label_id: null } });
  });

  const openLabels = async (user: ReturnType<typeof userEvent.setup>) => {
    await user.click(button(/^Label/));
    return screen.findByRole("group", { name: /^Labels for/ });
  };

  it("shows three states for several emails: all, some, none", async () => {
    const user = userEvent.setup();
    setup([item(THREAD.planning, U), item(THREAD.invoice, U)]); // planning has priority:high, invoice has nothing
    const group = await openLabels(user);
    const high = within(group).getByRole("checkbox", { name: /priority:high/ }) as HTMLInputElement;
    expect(high.indeterminate).toBe(true); // some
    expect(high).toHaveAttribute("aria-checked", "mixed");
    expect(within(group).getByRole("checkbox", { name: "news" })).not.toBeChecked(); // none
  });

  it("clicking 'some' applies the label to all of them at once; the bar stays and nothing is cleared", async () => {
    const user = userEvent.setup();
    const { requests, onClear } = setup([item(THREAD.planning, U), item(THREAD.invoice, U)]);
    const group = await openLabels(user);
    await user.click(within(group).getByRole("checkbox", { name: /priority:high/ }));
    await waitFor(() => expect(requests).toHaveLength(1));
    expect(requests[0]).toMatchObject({
      path: "/api/threads/labels",
      body: { thread_ids: [THREAD.planning, THREAD.invoice], add: [LABEL.priorityHigh], remove: [] },
    });
    expect(onClear).not.toHaveBeenCalled();
    expect(screen.getByRole("group", { name: /^Labels for/ })).toBeInTheDocument(); // the menu stays open
  });

  it("a ?label some of the selection has can only be removed from them", async () => {
    const user = userEvent.setup();
    const { requests } = setup([item(THREAD.roundup, LABEL.aiNews), item(THREAD.digest, LABEL.news)]);
    const group = await openLabels(user);
    await user.click(within(group).getByRole("checkbox", { name: /\?news/ }));
    await waitFor(() => expect(requests).toHaveLength(1));
    expect(requests[0]).toMatchObject({ path: "/api/threads/labels", body: { add: [], remove: [LABEL.aiNews] } });
  });

  it("makes a new label from the menu and adds it to the selection", async () => {
    const user = userEvent.setup();
    const { requests } = setup([item(THREAD.invoice, U), item(THREAD.lunch, U)]);
    const group = await openLabels(user);
    await user.type(within(group).getByRole("textbox", { name: "New label name" }), "  Receipts  {Enter}");
    await waitFor(() => expect(requests.map((request) => request.path)).toEqual(["/api/labels", "/api/threads/labels"]));
    expect(requests[0]!.body).toEqual({ name: "Receipts" });
    expect(requests[1]!.body).toEqual({ thread_ids: [THREAD.invoice, THREAD.lunch], add: ["Label_Receipts"], remove: [] });
  });

  it("checks a new name before asking the server, and shows the server's refusal", async () => {
    const user = userEvent.setup();
    server.use(http.post("/api/labels", () => apiError(409, "label_exists", "That label exists.")));
    const { requests } = setup([item(THREAD.invoice, U)]);
    const group = await openLabels(user);
    const name = within(group).getByRole("textbox", { name: "New label name" });
    await user.type(name, "NEWS{Enter}");
    expect(within(group).getByRole("alert")).toHaveTextContent("already exists");
    await user.clear(name);
    await user.type(name, "?mine{Enter}");
    expect(within(group).getByRole("alert")).toHaveTextContent("can't start with ?");
    expect(requests).toHaveLength(0);
    await user.clear(name);
    await user.type(name, "Fresh{Enter}");
    expect(await within(group).findByText("That label exists.")).toBeInTheDocument();
    expect(requests.map((request) => request.path)).toEqual(["/api/labels"]);
  });
});

describe("confirm classification", () => {
  it("appears only when every item is in an AI section, once, and confirms each in its own section", async () => {
    const user = userEvent.setup();
    const { requests, onClear } = setup([item(THREAD.roundup, LABEL.aiNews), item(THREAD.opening, LABEL.aiJob)]);
    expect(within(bar()).getAllByText(/Confirm classification/)).toHaveLength(1);
    await user.click(button("Confirm classification"));
    await waitFor(() => expect(onClear).toHaveBeenCalled());
    expect(requests).toHaveLength(1);
    expect(requests[0]).toMatchObject({
      path: "/api/threads/confirm",
      body: {
        items: [
          { thread_id: THREAD.roundup, ai_label_id: LABEL.aiNews },
          { thread_id: THREAD.opening, ai_label_id: LABEL.aiJob },
        ],
      },
    });
  });

  it("is absent when one item is not in an AI section", () => {
    setup([item(THREAD.roundup, LABEL.aiNews), item(THREAD.digest, LABEL.news)]);
    expect(within(bar()).queryByText(/Confirm classification/)).toBeNull();
  });

  it("is not repeated in the Actions menu", async () => {
    const user = userEvent.setup();
    setup([item(THREAD.roundup, LABEL.aiNews)]);
    await openMenu(user, /^Actions/);
    expect(usableItems()).toEqual(["Organize hierarchy"]);
    expect(screen.getByRole("menuitem", { name: /Confirm classification/ })).toHaveAttribute("data-disabled");
  });
});

describe("actions", () => {
  it("offers only the actions every checked row allows", async () => {
    const user = userEvent.setup();
    const { unmount } = setup([item(THREAD.invoice, U)]);
    await openMenu(user, /^Actions/);
    expect(usableItems()).toEqual(["Classify", "Organize hierarchy"]);
    unmount();

    setup([item(THREAD.invoice, U), item(THREAD.digest, LABEL.news)]);
    await openMenu(user, /^Actions/);
    expect(usableItems()).toEqual(["Organize hierarchy"]);
  });

  it("lists one-email-only actions too (Apply to jobs, Reply, Forward), off, but runs List job postings", async () => {
    const user = userEvent.setup();
    setup([item(THREAD.staff, LABEL.job)]);
    await openMenu(user, /^Actions/);
    expect(usableItems()).toEqual(["List job postings", "Organize hierarchy"]);
    expect(screen.getByRole("menuitem", { name: /Apply to jobs/ })).toHaveAttribute("data-disabled");
    expect(screen.getByRole("menuitem", { name: /Reply/ })).toHaveAttribute("data-disabled");
  });

  it("hides the Actions menu when no action is common to the checked rows", () => {
    setup([item(THREAD.invoice, "gone")]);
    expect(within(bar()).queryByRole("button", { name: /^Actions/ })).toBeNull();
  });

  it("starts one run for all checked threads", async () => {
    const user = userEvent.setup();
    const { requests, onClear } = setup([item(THREAD.invoice, U), item(THREAD.lunch, U)]);
    await openMenu(user, /^Actions/);
    await user.click(screen.getByRole("menuitem", { name: "Classify" }));
    await waitFor(() => expect(onClear).toHaveBeenCalled());
    expect(requests).toHaveLength(1);
    expect(requests[0]).toMatchObject({
      path: `/api/actions/${ACTION_ID.classify}/run`,
      body: { thread_ids: [THREAD.invoice, THREAD.lunch], section_key: U },
    });
    expect(await screen.findByText("Classify started")).toBeInTheDocument();
  });

  it("disables skill actions with the reason when Claude is not connected", async () => {
    const user = userEvent.setup();
    const { requests } = setup([item(THREAD.invoice, U)], { runnerReady: false });
    await openMenu(user, /^Actions/);
    const classify = screen.getByRole("menuitem", { name: /Classify/ });
    expect(classify).toHaveAttribute("data-disabled");
    expect(classify).toHaveTextContent("Claude is not connected");
    await user.click(classify);
    expect(requests).toHaveLength(0);
  });
});

describe("archive and delete", () => {
  it("archives the selection", async () => {
    const user = userEvent.setup();
    const { requests, onClear } = setup([item(THREAD.invoice, U), item(THREAD.digest, LABEL.news)]);
    await user.click(button("Archive"));
    await waitFor(() => expect(onClear).toHaveBeenCalled());
    expect(requests[0]).toMatchObject({ path: "/api/threads/archive", body: { thread_ids: [THREAD.invoice, THREAD.digest] } });
    expect(await screen.findByText("Archived 2 threads")).toBeInTheDocument();
  });

  it("asks before deleting, with the count, and does nothing on Cancel", async () => {
    const user = userEvent.setup();
    const { requests, onClear } = setup([item(THREAD.invoice, U), item(THREAD.lunch, U), item(THREAD.digest, LABEL.news)]);
    await user.click(button("Delete"));
    const dialog = await screen.findByRole("alertdialog");
    expect(dialog).toHaveTextContent("Delete 3 emails?");
    expect(requests).toHaveLength(0);
    await user.click(within(dialog).getByRole("button", { name: "Cancel" }));
    expect(requests).toHaveLength(0);
    expect(onClear).not.toHaveBeenCalled();

    await user.click(button("Delete"));
    await user.click(within(await screen.findByRole("alertdialog")).getByRole("button", { name: "Delete" }));
    await waitFor(() => expect(onClear).toHaveBeenCalled());
    expect(requests).toHaveLength(1);
    expect(requests[0]).toMatchObject({ path: "/api/threads/trash", body: { thread_ids: [THREAD.invoice, THREAD.lunch, THREAD.digest] } });
  });

  it("says 'Delete 1 email?' for one", async () => {
    const user = userEvent.setup();
    setup([item(THREAD.invoice, U)]);
    await user.click(button("Delete"));
    expect(await screen.findByRole("alertdialog")).toHaveTextContent("Delete 1 email?");
  });
});

describe("failures", () => {
  it("lists what failed, keeps those checked, and unchecks the rest", async () => {
    const user = userEvent.setup();
    server.use(
      http.post("/api/threads/archive", () =>
        HttpResponse.json({
          results: [
            { status: "ok", thread_id: THREAD.invoice },
            { status: "failed", thread_id: THREAD.lunch, error: "Gmail refused this thread." },
            { status: "ok", thread_id: THREAD.digest },
          ],
          inbox_patch: { labels: mockDb.labels, sections: [], threads: {}, removed_thread_ids: [THREAD.invoice, THREAD.digest] },
        }),
      ),
    );
    const { onClear, onRetain } = setup([item(THREAD.invoice, U), item(THREAD.lunch, U), item(THREAD.digest, LABEL.news)]);
    await user.click(button("Archive"));
    const alert = await screen.findByText(/1 of 3 could not be changed/);
    expect(alert).toBeInTheDocument();
    expect(onRetain).toHaveBeenCalledWith([THREAD.lunch]);
    expect(onClear).not.toHaveBeenCalled();
    const list = screen.getByRole("alert", { name: "" });
    expect(list).toHaveTextContent("Lunch on Friday?");
    expect(list).toHaveTextContent("Gmail refused this thread.");
    expect(list).not.toHaveTextContent("Invoice 2041");
  });

  it("keeps everything checked and says so when the whole request fails", async () => {
    const user = userEvent.setup();
    server.use(http.post("/api/threads/archive", () => apiError(502, "gmail_unavailable", "Gmail is down.")));
    const { onClear, onRetain } = setup([item(THREAD.invoice, U)]);
    await user.click(button("Archive"));
    expect(await screen.findByText(/Gmail is down\. Your selection is kept\./)).toBeInTheDocument();
    expect(onClear).not.toHaveBeenCalled();
    expect(onRetain).not.toHaveBeenCalled();
    expect(button("Archive")).toBeEnabled();
  });

  it("treats already confirmed and not applicable as done, not as failures", async () => {
    const user = userEvent.setup();
    server.use(
      http.post("/api/threads/confirm", () =>
        HttpResponse.json({
          results: [
            { status: "already_confirmed", thread_id: THREAD.roundup },
            { status: "not_applicable", thread_id: THREAD.opening },
          ],
          inbox_patch: { labels: mockDb.labels, sections: [], threads: {}, removed_thread_ids: [] },
        }),
      ),
    );
    const { onClear, onRetain } = setup([item(THREAD.roundup, LABEL.aiNews), item(THREAD.opening, LABEL.aiJob)]);
    await user.click(button("Confirm classification"));
    await waitFor(() => expect(onClear).toHaveBeenCalled());
    expect(onRetain).not.toHaveBeenCalled();
  });
});

describe("one click, one request", () => {
  it("disables every control while a request runs and sends it once", async () => {
    const user = userEvent.setup();
    let release: (() => void) | undefined;
    const gate = new Promise<void>((resolve) => (release = resolve));
    server.use(
      http.post("/api/threads/archive", async () => {
        await gate;
        return HttpResponse.json({
          results: [{ status: "ok", thread_id: THREAD.invoice }],
          inbox_patch: { labels: mockDb.labels, sections: [], threads: {}, removed_thread_ids: [THREAD.invoice] },
        });
      }),
    );
    const { requests, onClear } = setup([item(THREAD.invoice, U)]);
    await user.dblClick(button("Archive"));
    expect(within(bar()).getByText("Working")).toBeInTheDocument();
    for (const name of [/^Move to group/, /^Label/, "Archive", "Delete", "Clear"]) expect(button(name)).toBeDisabled();
    expect(onClear).not.toHaveBeenCalled();
    await act(async () => release?.());
    await waitFor(() => expect(onClear).toHaveBeenCalled());
    expect(requests).toHaveLength(1);
    expect(requests[0]!.key).toBeTruthy();
  });

  it("uses a new idempotency key for each click", async () => {
    const user = userEvent.setup();
    server.use(http.post("/api/threads/archive", () => apiError(502, "gmail_unavailable", "Down.")));
    const { requests } = setup([item(THREAD.invoice, U)]);
    await user.click(button("Archive"));
    await screen.findByText(/Your selection is kept/);
    await user.click(button("Archive"));
    await waitFor(() => expect(requests).toHaveLength(2));
    expect(requests[0]!.key).not.toEqual(requests[1]!.key);
  });
});

describe("rules and accessibility", () => {
  it("intersects action lists over sections and keeps every action the row menu has", () => {
    const inbox = buildInbox(mockDb);
    const sections = new Map(inbox.sections.map((section) => [section.key, section]));
    const keys = (items: BulkSelectionItem[]) => bulkActionItems(items, sections, mockDb.actions).map(({ action }) => action.key);
    const usable = (items: BulkSelectionItem[]) => bulkActionItems(items, sections, mockDb.actions).filter((entry) => !entry.blockedReason).map(({ action }) => action.key);
    expect(usable([item("a", U)])).toEqual(["classify", "organize-hierarchy"]);
    expect(usable([item("a", U), item("b", LABEL.news)])).toEqual(["organize-hierarchy"]);
    expect(usable([item("a", LABEL.job)])).toEqual(["list-job-postings", "organize-hierarchy"]);
    expect(keys([item("a", LABEL.job)])).toContain("apply-to-jobs");
    expect(keys([item("a", "gone")])).toEqual([]);
    expect(keys([])).toEqual([]);
  });

  it("reads the AI prefix from the labels and checks new names", () => {
    const { labels } = buildInbox(mockDb);
    expect(aiPrefixOf(labels)).toBe("?");
    expect(aiPrefixOf([])).toBe("?");
    expect(newLabelProblem("  ", labels)).toBe("Enter a name.");
    expect(newLabelProblem("x".repeat(101), labels)).toMatch(/at most 100/);
    expect(newLabelProblem("News", labels)).toMatch(/already exists/);
    expect(newLabelProblem("Receipts", labels)).toBeNull();
  });

  it("has no accessibility violations, bar and open menu", async () => {
    const user = userEvent.setup();
    const { container } = setup([item(THREAD.roundup, LABEL.aiNews), item(THREAD.opening, LABEL.aiJob)]);
    expect(await axe(container)).toHaveNoViolations();
    await openMenu(user, /^Move to group/);
    // A portalled menu sits outside any page landmark: that rule is about the page, not the menu.
    expect(await axe(document.body, { rules: { region: { enabled: false } } })).toHaveNoViolations();
  });
});

describe("a skill that takes several requests", () => {
  it("keeps ticked only what an error left unreached, and says how far it got", async () => {
    const user = userEvent.setup();
    const ids = [THREAD.invoice, THREAD.lunch];
    let calls = 0;
    server.use(
      http.post("/api/actions/:id/run", () => {
        calls += 1;
        if (calls === 2) return apiError(429, "rate_limited", "Today's limit is used up.");
        const run = { id: "run_1", action_id: ACTION_ID.organize, kind: "skill", status: "completed", thread_ids: [ids[0]], skill: "s" };
        const patch = { labels: mockDb.labels, sections: [], threads: {}, removed_thread_ids: [] };
        return HttpResponse.json({ runs: [run], archived: [], inbox_patch: patch, remaining: 1 }, { status: 202 });
      }),
    );
    const { onClear, onRetain } = setup(ids.map((id) => item(id, U)));
    await openMenu(user, /^Actions/);
    await user.click(screen.getByRole("menuitem", { name: "Organize hierarchy" }));
    expect(await screen.findByText("1 done, 1 not reached. It stays checked.")).toBeInTheDocument();
    expect(onRetain).toHaveBeenCalledWith([ids[1]]);
    expect(onClear).not.toHaveBeenCalled();
    expect(screen.getByRole("alert", { name: "" })).toHaveTextContent("Today's limit is used up.");
  });

  it("never sends a held-back email again in the repeats", async () => {
    const user = userEvent.setup();
    const ids = [THREAD.invoice, THREAD.lunch];
    const sent: unknown[] = [];
    server.use(
      http.post("/api/actions/:id/run", async ({ request }) => {
        sent.push(((await request.json()) as { thread_ids: string[] }).thread_ids);
        const patch = { labels: mockDb.labels, sections: [], threads: {}, removed_thread_ids: [] };
        const answer = { runs: [], archived: [], inbox_patch: patch, held_thread_ids: sent.length === 1 ? [ids[0]] : [], remaining: sent.length === 1 ? 1 : 0 };
        return HttpResponse.json(answer, { status: 202 });
      }),
    );
    setup(ids.map((id) => item(id, U)));
    await openMenu(user, /^Actions/);
    await user.click(screen.getByRole("menuitem", { name: "Organize hierarchy" }));
    await waitFor(() => expect(sent).toEqual([ids, [ids[1]]]));
  });
});
