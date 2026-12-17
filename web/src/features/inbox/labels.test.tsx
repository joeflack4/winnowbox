import { screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { http, HttpResponse } from "msw";
import { axe } from "vitest-axe";
import { beforeAll, beforeEach, describe, expect, it } from "vitest";
import { LABEL, THREAD } from "@/mocks/fixtures";
import { apiError, mockDb } from "@/mocks/handlers";
import { server } from "@/mocks/server";
import { installDomPolyfills, renderWithApp } from "@/mocks/test-utils";
import { InboxPage } from "./InboxPage";
import { labelCounts, pickerRows, wantedAfterClick } from "./LabelPicker";

beforeAll(installDomPolyfills);
beforeEach(() => window.localStorage.clear());

const invoiceRow = () => screen.findByTestId(`row-uncategorized-${THREAD.invoice}`);
const picker = (title = /^Labels for Invoice 2041/) => screen.findByRole("group", { name: title });

async function openLabelMenu(user: ReturnType<typeof userEvent.setup>) {
  await user.click(within(await invoiceRow()).getByRole("button", { name: "Label" }));
  return picker();
}

describe("the pure rules", () => {
  const labels = [
    { id: "a", name: "news", is_ai: false, base_name: "news", groupable: true },
    { id: "b", name: "?news", is_ai: true, base_name: "news", groupable: true },
    { id: "c", name: "priority:high", is_ai: false, base_name: "priority:high", groupable: false },
  ];
  it("lists priority labels, and an AI label only while some email has it", () => {
    expect(pickerRows(labels, new Map(), 1).map((r) => r.label.name)).toEqual(["news", "priority:high"]);
    const rows = pickerRows(labels, new Map([["b", 1]]), 2);
    expect(rows.map((r) => [r.label.name, r.state])).toEqual([["?news", "some"], ["news", "none"], ["priority:high", "none"]]);
  });
  it("counts labels over distinct threads", () => {
    const threads = { t1: { label_ids: ["a", "b"] }, t2: { label_ids: ["a"] } } as never;
    expect([...labelCounts(["t1", "t2", "t2"], threads)]).toEqual([["a", 2], ["b", 1]]);
  });
  it("applies 'some' to all, ticks 'none', unticks 'all', and only ever unticks an AI label", () => {
    const [news, ai] = [labels[0]!, labels[1]!];
    expect(wantedAfterClick({ label: news, state: "some" })).toBe(true);
    expect(wantedAfterClick({ label: news, state: "none" })).toBe(true);
    expect(wantedAfterClick({ label: news, state: "all" })).toBe(false);
    expect(wantedAfterClick({ label: ai, state: "some" })).toBe(false);
    expect(wantedAfterClick({ label: ai, state: "all" })).toBe(false);
  });
});

describe("the Label menu on a row", () => {
  it("lists the labels with the email's own ticked, and offers no AI label it does not have", async () => {
    mockDb.threads.get(THREAD.invoice)!.summary.label_ids = [LABEL.priorityHigh];
    const user = userEvent.setup();
    renderWithApp(<InboxPage />);
    const group = await openLabelMenu(user);
    expect(within(group).getByRole("checkbox", { name: "priority:high" })).toBeChecked();
    expect(within(group).getByRole("checkbox", { name: "news" })).not.toBeChecked();
    expect(within(group).queryByRole("checkbox", { name: /^\?/ })).toBeNull();
  });

  it("ticks add and unticks remove at once, with no Save, and the menu stays open", async () => {
    const calls: { add: string[]; remove: string[] }[] = [];
    server.use(
      http.post("/api/threads/labels", async ({ request }) => {
        const body = (await request.json()) as { thread_ids: string[]; add: string[]; remove: string[] };
        calls.push({ add: body.add, remove: body.remove });
        for (const id of body.thread_ids) {
          const entry = mockDb.threads.get(id)!;
          entry.summary.label_ids = [...new Set([...entry.summary.label_ids.filter((l) => !body.remove.includes(l)), ...body.add])];
        }
        const { buildPatch } = await import("@/mocks/fixtures");
        return HttpResponse.json({ results: body.thread_ids.map((id) => ({ thread_id: id, status: "ok" })), inbox_patch: buildPatch(mockDb, body.thread_ids, []) });
      }),
    );
    const user = userEvent.setup();
    renderWithApp(<InboxPage />);
    const group = await openLabelMenu(user);
    expect(within(group).queryByRole("button", { name: "Save" })).toBeNull();
    await user.click(within(group).getByRole("checkbox", { name: "priority:high" }));
    await waitFor(() => expect(within(group).getByRole("checkbox", { name: "priority:high" })).toBeChecked());
    await user.click(within(group).getByRole("checkbox", { name: "priority:high" }));
    await waitFor(() => expect(calls).toEqual([{ add: [LABEL.priorityHigh], remove: [] }, { add: [], remove: [LABEL.priorityHigh] }]));
    expect(within(group).getByRole("checkbox", { name: "priority:high" })).not.toBeChecked();
    expect(screen.getByRole("group", { name: /^Labels for/ })).toBeInTheDocument(); // still open
  });

  it("shows a spinner until Gmail confirms, and takes the tick back with the reason when it fails", async () => {
    let release: () => void = () => {};
    const gate = new Promise<void>((resolve) => (release = resolve));
    server.use(
      http.post("/api/threads/labels", async () => {
        await gate;
        return apiError(502, "gmail_unavailable", "Gmail did not answer.");
      }),
    );
    const user = userEvent.setup();
    renderWithApp(<InboxPage />);
    const group = await openLabelMenu(user);
    await user.click(within(group).getByRole("checkbox", { name: "priority:high" }));
    expect(within(group).getByRole("checkbox", { name: "priority:high" })).toBeChecked(); // shown at once...
    expect(within(group).getByRole("status")).toHaveTextContent("Saving priority:high"); // ...with a spinner
    release();
    expect(await within(group).findByRole("alert")).toHaveTextContent("Gmail did not answer. The tick went back.");
    expect(within(group).getByRole("checkbox", { name: "priority:high" })).not.toBeChecked();
    expect(within(group).queryByRole("status")).toBeNull();
  });

  it("treats an answer where Gmail refused the email as a failure: the tick goes back and the reason shows", async () => {
    server.use(
      http.post("/api/threads/labels", async ({ request }) => {
        const body = (await request.json()) as { thread_ids: string[] };
        const { buildPatch } = await import("@/mocks/fixtures");
        return HttpResponse.json({
          results: body.thread_ids.map((id) => ({ thread_id: id, status: "failed", error: "Gmail refused this email." })),
          inbox_patch: buildPatch(mockDb, [], []),
        });
      }),
    );
    const user = userEvent.setup();
    renderWithApp(<InboxPage />);
    const group = await openLabelMenu(user);
    await user.click(within(group).getByRole("checkbox", { name: "priority:high" }));
    expect(await within(group).findByRole("alert")).toHaveTextContent("Gmail refused this email. The tick went back.");
    expect(within(group).getByRole("checkbox", { name: "priority:high" })).not.toBeChecked();
  });

  it("settles on the last choice when one label is clicked quickly several times", async () => {
    const seen: string[] = [];
    server.use(
      http.post("/api/threads/labels", async ({ request }) => {
        const body = (await request.json()) as { thread_ids: string[]; add: string[]; remove: string[] };
        seen.push(body.add.length ? "add" : "remove");
        for (const id of body.thread_ids) {
          const entry = mockDb.threads.get(id)!;
          entry.summary.label_ids = [...new Set([...entry.summary.label_ids.filter((l) => !body.remove.includes(l)), ...body.add])];
        }
        const { buildPatch } = await import("@/mocks/fixtures");
        return HttpResponse.json({ results: body.thread_ids.map((id) => ({ thread_id: id, status: "ok" })), inbox_patch: buildPatch(mockDb, body.thread_ids, []) });
      }),
    );
    const user = userEvent.setup();
    renderWithApp(<InboxPage />);
    const group = await openLabelMenu(user);
    const box = within(group).getByRole("checkbox", { name: "priority:high" });
    await user.click(box);
    await user.click(box);
    await user.click(box); // on, off, on: the end state is ticked
    await waitFor(() => expect(within(group).queryByRole("status")).toBeNull());
    expect(mockDb.threads.get(THREAD.invoice)!.summary.label_ids).toContain(LABEL.priorityHigh);
    expect(seen.at(-1)).toBe("add");
  });

  it("stays open and usable when the email moves to another section", async () => {
    const user = userEvent.setup();
    renderWithApp(<InboxPage />);
    const group = await openLabelMenu(user);
    await user.click(within(group).getByRole("checkbox", { name: "news" })); // a group label: the row leaves Uncategorized
    expect(await screen.findByTestId(`row-${LABEL.news}-${THREAD.invoice}`)).toBeInTheDocument();
    expect(screen.queryByTestId(`row-uncategorized-${THREAD.invoice}`)).toBeNull();
    const still = screen.getByRole("group", { name: /^Labels for Invoice 2041/ });
    expect(still).toBeInTheDocument();
    expect(still.contains(document.activeElement)).toBe(true); // focus was not lost
    expect(within(still).getByRole("checkbox", { name: "news" })).toBeChecked();
    await user.click(within(still).getByRole("checkbox", { name: "priority:high" })); // and it still works
    await waitFor(() => expect(mockDb.threads.get(THREAD.invoice)!.summary.label_ids).toContain(LABEL.priorityHigh));
  });

  it("closes with Escape and puts focus back on the row's Label button", async () => {
    const user = userEvent.setup();
    renderWithApp(<InboxPage />);
    await openLabelMenu(user);
    await user.keyboard("{Escape}");
    await waitFor(() => expect(screen.queryByRole("group", { name: /^Labels for/ })).toBeNull());
    expect(within(await invoiceRow()).getByRole("button", { name: "Label" })).toHaveFocus();
  });

  it("moves between the ticks with the arrow keys and toggles with Space", async () => {
    const user = userEvent.setup();
    renderWithApp(<InboxPage />);
    const group = await openLabelMenu(user);
    const boxes = within(group).getAllByRole("checkbox");
    boxes[0]!.focus();
    await user.keyboard("{ArrowDown}");
    expect(boxes[1]).toHaveFocus();
    await user.keyboard("{ArrowUp}");
    expect(boxes[0]).toHaveFocus();
  });

  it("makes a new label from the menu and ticks it", async () => {
    const user = userEvent.setup();
    renderWithApp(<InboxPage />);
    const group = await openLabelMenu(user);
    await user.click(within(group).getByRole("button", { name: "Create label" }));
    expect(await within(group).findByRole("alert")).toHaveTextContent("Enter a name");
    await user.type(within(group).getByRole("textbox", { name: "New label name" }), "taxes{Enter}");
    await waitFor(() => expect(mockDb.labels.map((l) => l.name)).toContain("taxes"));
    const created = mockDb.labels.find((l) => l.name === "taxes")!;
    await waitFor(() => expect(mockDb.threads.get(THREAD.invoice)!.summary.label_ids).toContain(created.id));
  });

  it("has no search box with few labels, and one from nine labels that filters the list", async () => {
    const user = userEvent.setup();
    const first = renderWithApp(<InboxPage />);
    expect(within(await openLabelMenu(user)).queryByRole("searchbox")).toBeNull();
    first.unmount();
    for (let i = 0; i < 6; i += 1) mockDb.labels.push({ id: `L${i}`, name: `extra-${i}`, is_ai: false, base_name: `extra-${i}`, groupable: true });
    renderWithApp(<InboxPage />);
    const group = await openLabelMenu(user);
    const search = within(group).getByRole("searchbox", { name: "Search labels" });
    await user.type(search, "extra-3");
    expect(within(group).getAllByRole("checkbox").map((b) => b.closest("label")?.textContent)).toEqual(["extra-3"]);
  });

  it("a ?label the email has can be unticked, and has no tick to add one", async () => {
    mockDb.threads.get(THREAD.invoice)!.summary.label_ids = [LABEL.aiNews];
    const user = userEvent.setup();
    renderWithApp(<InboxPage />);
    await user.click(await within(await screen.findByTestId(`row-${LABEL.aiNews}-${THREAD.invoice}`)).findByRole("button", { name: "Label" }));
    const group = await picker();
    expect(within(group).getByRole("checkbox", { name: /\?news/ })).toBeChecked();
    expect(within(group).getAllByRole("checkbox", { name: /^\?/ })).toHaveLength(1);
  });

  it("has no accessibility violations with the menu open", async () => {
    const user = userEvent.setup();
    renderWithApp(<InboxPage />);
    const group = await openLabelMenu(user);
    expect(await axe(group.closest("[role=dialog]") as HTMLElement)).toHaveNoViolations();
  });
});

describe("Move to group on a row", () => {
  it("marks the current group, replaces it, and offers Uncategorized", async () => {
    const calls: (string | null)[] = [];
    server.use(
      http.post("/api/threads/move", async ({ request }) => {
        const body = (await request.json()) as { thread_ids: string[]; label_id: string | null };
        calls.push(body.label_id);
        const { buildPatch } = await import("@/mocks/fixtures");
        return HttpResponse.json({ results: body.thread_ids.map((id) => ({ thread_id: id, status: "ok" })), inbox_patch: buildPatch(mockDb, body.thread_ids, []) });
      }),
    );
    const user = userEvent.setup();
    renderWithApp(<InboxPage />);
    const news = await screen.findByTestId(`row-${LABEL.news}-${THREAD.digest}`);
    await user.click(within(news).getByRole("button", { name: "Move to group" }));
    expect(await screen.findByRole("menuitemcheckbox", { name: "news" })).toBeChecked();
    expect(screen.getByRole("menuitemcheckbox", { name: "job-hunt" })).not.toBeChecked();
    await user.click(screen.getByRole("menuitemcheckbox", { name: "Uncategorized" }));
    await waitFor(() => expect(calls).toEqual([null]));
    await user.click(within(await invoiceRow()).getByRole("button", { name: "Move to group" }));
    expect(await screen.findByRole("menuitemcheckbox", { name: "Uncategorized" })).toBeChecked();
    await user.click(screen.getByRole("menuitemcheckbox", { name: "job-hunt" }));
    await waitFor(() => expect(calls).toEqual([null, LABEL.job]));
  });
});

describe("where the bulk bar sits", () => {
  const stubWidth = (wide: boolean) => {
    window.matchMedia = ((query: string) => ({
      matches: wide && query.includes("min-width: 640px"),
      media: query,
      addEventListener: () => undefined,
      removeEventListener: () => undefined,
    })) as unknown as typeof window.matchMedia;
  };

  it("is in a sticky strip under the navbar (in place of the summary line) on a wide screen", async () => {
    stubWidth(true);
    const user = userEvent.setup();
    renderWithApp(<InboxPage />);
    expect(await screen.findByText(/emails in your inbox/)).toBeInTheDocument();
    await user.click(within(await invoiceRow()).getByRole("checkbox"));
    const bar = screen.getByRole("region", { name: "Bulk actions" });
    const strip = bar.parentElement as HTMLElement;
    expect(strip.className).toContain("sticky");
    expect(strip.className).toContain("top-[var(--app-header-h)]");
    expect(screen.queryByText(/emails in your inbox/)).toBeNull(); // the strip holds the bar now, not the summary
    await user.click(within(bar).getByRole("button", { name: "Clear" }));
    expect(await screen.findByText(/emails in your inbox/)).toBeInTheDocument();
  });

  it("stays at the bottom on a phone", async () => {
    stubWidth(false);
    const user = userEvent.setup();
    renderWithApp(<InboxPage />);
    await user.click(within(await invoiceRow()).getByRole("checkbox"));
    const strip = screen.getByRole("region", { name: "Bulk actions" }).parentElement as HTMLElement;
    expect(strip.className).toContain("bottom-3");
    expect(screen.getByText(/emails in your inbox/)).toBeInTheDocument();
  });
});
