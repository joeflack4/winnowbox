import { screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { http, HttpResponse } from "msw";
import { axe } from "vitest-axe";
import { beforeAll, beforeEach, describe, expect, it, vi } from "vitest";
import { ACTION_ID, LABEL, THREAD, makeRun } from "@/mocks/fixtures";
import { apiError, mockDb } from "@/mocks/handlers";
import { server } from "@/mocks/server";
import { installDomPolyfills, renderWithApp } from "@/mocks/test-utils";
import { COLLAPSED_STORAGE_KEY } from "./collapse";
import { InboxPage } from "./InboxPage";

beforeAll(installDomPolyfills);
beforeEach(() => window.localStorage.clear());

const sectionTitles = () => screen.getAllByRole("heading", { level: 2 }).map((h) => h.textContent);

describe("sections", () => {
  it("shows Uncategorized first, each ?label after its base, with an AI badge and counts", async () => {
    renderWithApp(<InboxPage />);
    await screen.findByTestId("section-uncategorized");
    expect(sectionTitles()).toEqual(["Uncategorized", "job-hunt", "?job-hunt", "news", "?news"].map((t) => expect.stringContaining(t)));
    expect(within(screen.getByTestId(`section-${LABEL.aiNews}`)).getByText("AI, unconfirmed")).toBeInTheDocument();
    expect(within(screen.getByTestId(`section-${LABEL.news}`)).queryByText("AI, unconfirmed")).toBeNull();
    expect(screen.getByRole("button", { name: /Uncategorized/ })).toHaveTextContent("3");
  });

  it("shows the other person on a row the owner answered last, with the address for the tooltip and readers", async () => {
    renderWithApp(<InboxPage />);
    const row = await screen.findByTestId(`row-uncategorized-${THREAD.lunch}`);
    expect(within(row).getByText("You, Sam Ortiz")).toBeInTheDocument();
    expect(within(row).getByText("You, Sam Ortiz <sam@example.com>")).toHaveClass("sr-only");
    expect(within(row).queryByText(/Demo Owner/)).toBeNull();
  });

  it("keeps Uncategorized first and shows 'Inbox is empty.' with no mail", async () => {
    mockDb.threads.clear();
    renderWithApp(<InboxPage />);
    expect(await screen.findByText("Inbox is empty.")).toBeInTheDocument();
    expect(sectionTitles()[0]).toContain("Uncategorized");
  });

  it("says 'Nothing to sort' when only Uncategorized is empty", async () => {
    for (const id of [THREAD.planning, THREAD.invoice, THREAD.lunch]) mockDb.threads.delete(id);
    renderWithApp(<InboxPage />);
    expect(await screen.findByText("Nothing to sort")).toBeInTheDocument();
  });

  it("collapses a section and remembers it in this browser", async () => {
    const user = userEvent.setup();
    const first = renderWithApp(<InboxPage />);
    const header = await screen.findByRole("button", { name: /^news/ });
    expect(header).toHaveAttribute("aria-expanded", "true");
    await user.click(header);
    expect(header).toHaveAttribute("aria-expanded", "false");
    expect(screen.queryByText("Weekly digest: tooling")).toBeNull();
    expect(window.localStorage.getItem(COLLAPSED_STORAGE_KEY)).toContain(LABEL.news);
    first.unmount();

    renderWithApp(<InboxPage />);
    expect(await screen.findByRole("button", { name: /^news/ })).toHaveAttribute("aria-expanded", "false");
    expect(screen.queryByText("Weekly digest: tooling")).toBeNull();
  });

  it("has no accessibility violations", async () => {
    const { container } = renderWithApp(<InboxPage />);
    await screen.findByTestId("section-uncategorized");
    expect(await axe(container)).toHaveNoViolations();
  });
});

describe("row actions", () => {
  it("shows five buttons in all (Move, Label, Archive, then two actions) and an ellipsis menu with every action and Delete", async () => {
    const user = userEvent.setup();
    renderWithApp(<InboxPage />);
    const invoice = await screen.findByTestId(`row-uncategorized-${THREAD.invoice}`);
    const group = within(invoice).getByRole("group", { name: /Actions for/ });
    const names = within(group).getAllByRole("button").map((b) => b.getAttribute("aria-label"));
    expect(names).toEqual(["Move to group", "Label", "Archive", "Classify", "Organize hierarchy", "More actions"]);

    await user.click(within(group).getByRole("button", { name: "More actions" }));
    const items = (await screen.findAllByRole("menuitem")).map((item) => item.textContent);
    expect(items).toEqual(["Classify", "Organize hierarchy", "Reply", "Forward", "Delete"]); // every action, then Delete last
    expect(screen.getAllByRole("separator")).toHaveLength(1);
  });

  it("cuts the buttons from the right when the setting is lower, and the menu takes the rest", async () => {
    const user = userEvent.setup();
    server.use(
      http.get("/api/settings", () =>
        HttpResponse.json({ label_order: [], non_group_prefixes: [], non_group_names: [], ai_prefix: "?", row_buttons: 2, runner_max_fires_per_hour: 600, runner_max_concurrent_runs: 5, keep_mail_on_server: false, help_assistant: true }),
      ),
    );
    renderWithApp(<InboxPage />);
    const invoice = await screen.findByTestId(`row-uncategorized-${THREAD.invoice}`);
    const group = within(invoice).getByRole("group", { name: /Actions for/ });
    await waitFor(() =>
      expect(within(group).getAllByRole("button").map((b) => b.getAttribute("aria-label"))).toEqual(["Move to group", "Label", "More actions"]),
    );
    await user.click(within(group).getByRole("button", { name: "More actions" }));
    const items = (await screen.findAllByRole("menuitem")).map((item) => item.textContent);
    // the cut-off Archive first, a line, every action, a line, then Delete
    expect(items).toEqual(["Archive", "Classify", "Organize hierarchy", "Reply", "Forward", "Delete"]);
    expect(screen.getAllByRole("separator")).toHaveLength(2);
  });

  it("always has the ellipsis, even when the row has no actions", async () => {
    mockDb.actions = [];
    renderWithApp(<InboxPage />);
    const invoice = await screen.findByTestId(`row-uncategorized-${THREAD.invoice}`);
    const group = within(invoice).getByRole("group", { name: /Actions for/ });
    expect(within(group).getByRole("button", { name: "More actions" })).toBeInTheDocument();
    expect(within(group).queryByRole("separator")).toBeNull();
    await userEvent.setup().click(within(group).getByRole("button", { name: "More actions" }));
    expect((await screen.findAllByRole("menuitem")).map((item) => item.textContent)).toEqual(["Delete"]);
  });

  it("confirms directly, disables the row until the server answers, then moves it", async () => {
    const user = userEvent.setup();
    let release: () => void = () => {};
    const gate = new Promise<void>((resolve) => (release = resolve));
    server.use(
      http.post("/api/threads/confirm", async ({ request }) => {
        await gate;
        const body = (await request.json()) as { items: { thread_id: string; ai_label_id: string }[] };
        // the real handler's logic, after the gate
        const entry = mockDb.threads.get(body.items[0]!.thread_id)!;
        entry.summary.label_ids = [LABEL.news];
        const { buildPatch } = await import("@/mocks/fixtures");
        return HttpResponse.json({
          results: [{ status: "ok", thread_id: entry.summary.id }],
          inbox_patch: buildPatch(mockDb, [entry.summary.id], []),
        });
      }),
    );
    renderWithApp(<InboxPage />);
    const aiRow = await screen.findByTestId(`row-${LABEL.aiNews}-${THREAD.roundup}`);
    await user.click(within(aiRow).getByRole("button", { name: "Confirm classification" }));

    expect(aiRow).toHaveAttribute("aria-busy", "true");
    expect(within(aiRow).getByRole("button", { name: "Archive" })).toBeDisabled();
    expect(within(aiRow).getByRole("checkbox")).toBeDisabled();
    expect(within(aiRow).getByRole("status")).toBeInTheDocument();
    // not moved yet: the row changes only after the server's answer
    expect(screen.queryByTestId(`row-${LABEL.news}-${THREAD.roundup}`)).toBeNull();

    release();
    expect(await screen.findByTestId(`row-${LABEL.news}-${THREAD.roundup}`)).toBeInTheDocument();
    expect(screen.queryByTestId(`row-${LABEL.aiNews}-${THREAD.roundup}`)).toBeNull();
    expect(await screen.findByText("Confirmed")).toBeInTheDocument();
  });

  it("keeps the row as it was and shows a toast when the server refuses", async () => {
    const user = userEvent.setup();
    server.use(http.post("/api/threads/archive", () => apiError(502, "gmail_unavailable", "Gmail did not answer.")));
    renderWithApp(<InboxPage />);
    const invoice = await screen.findByTestId(`row-uncategorized-${THREAD.invoice}`);
    await user.click(within(invoice).getByRole("button", { name: "Archive" }));
    expect(await screen.findByText("Gmail did not answer.")).toBeInTheDocument();
    expect(screen.getByTestId(`row-uncategorized-${THREAD.invoice}`)).toBeInTheDocument();
    expect(within(screen.getByTestId(`row-uncategorized-${THREAD.invoice}`)).getByRole("button", { name: "Archive" })).toBeEnabled();
  });

  it("uses a new Idempotency-Key for each click", async () => {
    const user = userEvent.setup();
    const keys: (string | null)[] = [];
    server.use(
      http.post("/api/threads/archive", ({ request }) => {
        keys.push(request.headers.get("idempotency-key"));
        return apiError(502, "gmail_unavailable", "Gmail did not answer.");
      }),
    );
    renderWithApp(<InboxPage />);
    const invoice = await screen.findByTestId(`row-uncategorized-${THREAD.invoice}`);
    await user.click(within(invoice).getByRole("button", { name: "Archive" }));
    await waitFor(() => expect(within(invoice).getByRole("button", { name: "Archive" })).toBeEnabled());
    await user.click(within(invoice).getByRole("button", { name: "Archive" }));
    await waitFor(() => expect(keys).toHaveLength(2));
    expect(keys[0]).not.toBe(keys[1]);
  });

  it("archives directly", async () => {
    const user = userEvent.setup();
    renderWithApp(<InboxPage />);
    const invoice = await screen.findByTestId(`row-uncategorized-${THREAD.invoice}`);
    await user.click(within(invoice).getByRole("button", { name: "Archive" }));
    await waitFor(() => expect(screen.queryByTestId(`row-uncategorized-${THREAD.invoice}`)).toBeNull());
  });

  it("asks before deleting and does nothing on Cancel", async () => {
    const user = userEvent.setup();
    let calls = 0;
    server.use(
      http.post("/api/threads/trash", () => {
        calls += 1;
        return HttpResponse.json({ results: [], inbox_patch: { labels: [], sections: [], threads: {}, removed_thread_ids: [] } });
      }),
    );
    renderWithApp(<InboxPage />);
    const invoice = await screen.findByTestId(`row-uncategorized-${THREAD.invoice}`);
    await user.click(within(invoice).getByRole("button", { name: "More actions" }));
    await user.click(await screen.findByRole("menuitem", { name: "Delete" }));
    const dialog = await screen.findByRole("alertdialog");
    expect(calls).toBe(0);
    await user.click(within(dialog).getByRole("button", { name: "Cancel" }));
    expect(calls).toBe(0);

    await user.click(within(invoice).getByRole("button", { name: "More actions" }));
    await user.click(await screen.findByRole("menuitem", { name: "Delete" }));
    await user.click(within(await screen.findByRole("alertdialog")).getByRole("button", { name: "Delete" }));
    await waitFor(() => expect(calls).toBe(1));
  });

  it("starts a run for Classify and shows the working badge", async () => {
    const user = userEvent.setup();
    let body: unknown;
    server.use(
      http.post("/api/actions/:id/run", async ({ request, params }) => {
        body = { id: params.id, ...((await request.json()) as object) };
        const run = makeRun({ thread_ids: [THREAD.invoice] });
        mockDb.runs.push(run);
        return HttpResponse.json(
          { runs: [run], archived: [], inbox_patch: { labels: mockDb.labels, sections: (await import("@/mocks/fixtures")).buildSections(mockDb), threads: {}, removed_thread_ids: [] } },
          { status: 202 },
        );
      }),
    );
    renderWithApp(<InboxPage />);
    const invoice = await screen.findByTestId(`row-uncategorized-${THREAD.invoice}`);
    await user.click(within(invoice).getByRole("button", { name: "Classify" }));
    expect(await screen.findByText("Classify started")).toBeInTheDocument();
    expect(body).toEqual({ id: ACTION_ID.classify, thread_ids: [THREAD.invoice], section_key: "uncategorized", args: null });
    expect(await within(invoice).findByRole("button", { name: /Working/ })).toBeInTheDocument();
  });

  it("opens the thread in place for Reply, and closes it from the subject", async () => {
    const user = userEvent.setup();
    renderWithApp(<InboxPage />);
    const invoice = await screen.findByTestId(`row-uncategorized-${THREAD.invoice}`);
    expect(within(invoice).queryByRole("region", { name: /^Thread: / })).toBeNull();
    await user.click(within(invoice).getByRole("button", { name: "More actions" }));
    await user.click(await screen.findByRole("menuitem", { name: "Reply" }));
    expect(within(invoice).getByRole("region", { name: "Thread: Invoice 2041 is ready" })).toBeInTheDocument();
    const subject = within(invoice).getByRole("button", { name: "Invoice 2041 is ready" });
    expect(subject).toHaveAttribute("aria-expanded", "true");
    await user.click(subject);
    expect(within(invoice).queryByRole("region", { name: /^Thread: / })).toBeNull();
  });

  it("opens the job panel for Apply to jobs without starting a run", async () => {
    const user = userEvent.setup();
    let started = 0;
    server.use(http.post("/api/actions/:id/run", () => ((started += 1), HttpResponse.json({}, { status: 202 }))));
    renderWithApp(<InboxPage />);
    const staff = await screen.findByTestId(`row-${LABEL.job}-${THREAD.staff}`);
    await user.click(within(staff).getByRole("button", { name: "Apply to jobs" }));
    expect(await screen.findByRole("dialog")).toHaveTextContent("Apply to jobs");
    expect(started).toBe(0);
  });

  it("copies the hierarchy in the copy stage from the click and shows a toast", async () => {
    const user = userEvent.setup();
    const writeText = vi.fn().mockResolvedValue(undefined);
    Object.defineProperty(navigator, "clipboard", { value: { writeText }, configurable: true });
    renderWithApp(<InboxPage />);
    const lunch = await screen.findByTestId(`row-uncategorized-${THREAD.lunch}`);
    await user.click(within(lunch).getByRole("button", { name: "Copy hierarchy" }));
    expect(writeText).toHaveBeenCalledWith("Lunch\n  Friday\n    Noon");
    expect(await screen.findByText("Copied to clipboard")).toBeInTheDocument();
  });

  it("runs Organize hierarchy in the run stage", async () => {
    const user = userEvent.setup();
    renderWithApp(<InboxPage />);
    const invoice = await screen.findByTestId(`row-uncategorized-${THREAD.invoice}`);
    await user.click(within(invoice).getByRole("button", { name: "Organize hierarchy" }));
    expect(await screen.findByText("Organize hierarchy started")).toBeInTheDocument();
    expect(mockDb.runs).toHaveLength(1);
  });

  it("disables skill actions with a reason when Claude is not connected, but not built-in ones", async () => {
    mockDb.status = { ...mockDb.status, runner: { state: "not_connected", delivery: "callback" } };
    renderWithApp(<InboxPage />);
    const invoice = await screen.findByTestId(`row-uncategorized-${THREAD.invoice}`);
    expect(within(invoice).getByRole("button", { name: "Classify" })).toHaveAttribute("aria-disabled", "true");
    expect(within(invoice).getByRole("button", { name: "Archive" })).not.toHaveAttribute("aria-disabled");
  });
});

describe("selection", () => {
  it("selects by thread across sections but remembers the section it was checked in", async () => {
    const user = userEvent.setup();
    // roundup is in ?news and also in job-hunt
    mockDb.threads.get(THREAD.roundup)!.summary.label_ids = [LABEL.aiNews, LABEL.job];
    renderWithApp(<InboxPage />);
    const inAi = await screen.findByTestId(`row-${LABEL.aiNews}-${THREAD.roundup}`);
    const inJob = screen.getByTestId(`row-${LABEL.job}-${THREAD.roundup}`);
    await user.click(within(inJob).getByRole("checkbox"));
    expect(within(inAi).getByRole("checkbox")).toBeChecked();
    expect(within(inJob).getByRole("checkbox")).toBeChecked();
    // the bulk bar is mounted and the selection is one thread
    expect(screen.getByRole("region", { name: "Bulk actions" })).toHaveTextContent(/1 selected/);
    await user.click(within(inAi).getByRole("checkbox"));
    expect(within(inJob).getByRole("checkbox")).not.toBeChecked();
    expect(screen.queryByRole("region", { name: "Bulk actions" })).toBeNull();
  });
});
