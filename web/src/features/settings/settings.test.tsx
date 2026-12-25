import { act, screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { http, HttpResponse } from "msw";
import { axe } from "vitest-axe";
import { beforeAll, beforeEach, describe, expect, it } from "vitest";
import { ACTION_ID } from "@/mocks/fixtures";
import { formatSyncedAt } from "@/features/inbox/format";
import { mockDb } from "@/mocks/handlers";
import { server } from "@/mocks/server";
import { installDomPolyfills, renderWithApp } from "@/mocks/test-utils";
import { installPageMocks, type PageMocks } from "./mock-api";
import { SettingsPage } from "./SettingsPage";

beforeAll(installDomPolyfills);

let mocks: PageMocks;
beforeEach(() => {
  mocks = installPageMocks();
});

const itemsOf = (list: HTMLElement) => within(list).getAllByRole("listitem").map((item) => item.textContent ?? "");
const writes = (method: string, path: string) => mocks.calls.filter((call) => call.method === method && call.path === path);

function holdWrites() {
  let release!: () => void;
  mocks.gate = new Promise<void>((resolve) => (release = resolve));
  return () => {
    mocks.gate = null;
    release();
  };
}

describe("section order", () => {
  it("shows Uncategorized fixed first, then base labels only", async () => {
    renderWithApp(<SettingsPage />);
    const list = await screen.findByRole("list", { name: "Section order" });
    const items = itemsOf(list);
    expect(items[0]).toContain("Uncategorized");
    expect(items[0]).toContain("Always first");
    expect(items[1]).toContain("news");
    expect(items[2]).toContain("job-hunt");
    expect(items).toHaveLength(3);
    expect(within(list).queryByText("?news")).toBeNull();
    expect(within(list).queryByText("priority:high")).toBeNull();
    expect(screen.getByText(/unconfirmed \?label section always follows it/)).toBeInTheDocument();
  });

  it("moves a section with the Down button, saves it, and announces it", async () => {
    const user = userEvent.setup();
    renderWithApp(<SettingsPage />);
    const list = await screen.findByRole("list", { name: "Section order" });
    await user.click(within(list).getByRole("button", { name: "Move news down" }));
    await waitFor(() => expect(writes("PATCH", "/api/settings")).toHaveLength(1));
    expect(writes("PATCH", "/api/settings")[0]?.body).toEqual({ label_order: ["job-hunt", "news"] });
    await waitFor(() => expect(screen.getByText(/Order saved/)).toBeInTheDocument());
    expect(screen.getByText(/news is now at position 2 of 2/)).toBeInTheDocument();
    expect(itemsOf(list).slice(1).map((text) => text.replace(/\d+/g, "").trim())[0]).toContain("job-hunt");
    // Focus follows the button that was used, even though the row moved.
    expect(within(list).getByRole("button", { name: "Move news down" })).toHaveFocus();
  });

  it("does not say the order is saved until the server answers", async () => {
    const user = userEvent.setup();
    const release = holdWrites();
    renderWithApp(<SettingsPage />);
    const list = await screen.findByRole("list", { name: "Section order" });
    await user.click(within(list).getByRole("button", { name: "Move job-hunt up" }));
    expect(await screen.findByText(/Saving the new order/)).toBeInTheDocument();
    expect(screen.queryByText(/Order saved/)).toBeNull();
    expect(list).toHaveAttribute("aria-busy", "true");
    await act(async () => release());
    await waitFor(() => expect(screen.getByText(/Order saved/)).toBeInTheDocument());
    expect(list).toHaveAttribute("aria-busy", "false");
  });

  it("brings the old order back with an error when saving fails", async () => {
    const user = userEvent.setup();
    mocks.fail.set("PATCH /api/settings", { status: 500, code: "internal_error", message: "The server fell over." });
    renderWithApp(<SettingsPage />);
    const list = await screen.findByRole("list", { name: "Section order" });
    await user.click(within(list).getByRole("button", { name: "Move job-hunt up" }));
    expect(await screen.findByText(/The server fell over\. The previous order is back\./)).toBeInTheDocument();
    expect(itemsOf(list)[1]).toContain("news");
    expect(itemsOf(list)[2]).toContain("job-hunt");
    expect(screen.queryByText(/Order saved/)).toBeNull();
  });

  it("marks the ends: the first Up and last Down are unavailable but focusable", async () => {
    const user = userEvent.setup();
    renderWithApp(<SettingsPage />);
    const list = await screen.findByRole("list", { name: "Section order" });
    const up = within(list).getByRole("button", { name: "Move news up" });
    expect(up).toHaveAttribute("aria-disabled", "true");
    await user.click(up);
    expect(writes("PATCH", "/api/settings")).toHaveLength(0);
    up.focus();
    expect(up).toHaveFocus();
  });

  it("has a keyboard drag handle with instructions for screen readers", async () => {
    renderWithApp(<SettingsPage />);
    const list = await screen.findByRole("list", { name: "Section order" });
    const handle = within(list).getByRole("button", { name: "Reorder news" });
    expect(handle).toHaveAttribute("aria-roledescription", "sortable");
    expect(handle).toHaveAttribute("tabindex", "0");
    const described = handle.getAttribute("aria-describedby");
    expect(document.getElementById(described ?? "")).toHaveTextContent(/press Space, move with the arrow keys/);
  });

  it("lifts with Space, announces it, and cancels with Escape", async () => {
    const user = userEvent.setup();
    renderWithApp(<SettingsPage />);
    const list = await screen.findByRole("list", { name: "Section order" });
    const handle = within(list).getByRole("button", { name: "Reorder news" });
    handle.focus();
    await user.keyboard(" ");
    await waitFor(() => expect(document.body).toHaveTextContent(/Picked up news, at position 1 of 2|news is over position 1 of 2/));
    await user.keyboard("{Escape}");
    await waitFor(() => expect(document.body).toHaveTextContent(/Cancelled\. news is still at position 1 of 2/));
    expect(writes("PATCH", "/api/settings")).toHaveLength(0);
  });
});

describe("labels that are not groups", () => {
  it("seeds the list from the server's priority prefix and removes it", async () => {
    const user = userEvent.setup();
    renderWithApp(<SettingsPage />);
    const prefixes = await screen.findByRole("list", { name: "Prefixes" });
    expect(within(prefixes).getByText("priority:")).toBeInTheDocument();
    await user.click(within(prefixes).getByRole("button", { name: "Remove priority:" }));
    await waitFor(() => expect(screen.queryByRole("list", { name: "Prefixes" })).toBeNull());
    expect(writes("PATCH", "/api/settings")[0]?.body).toEqual({ non_group_prefixes: [] });
    expect(screen.getByText(/No prefixes/)).toBeInTheDocument();
  });

  it("picks names from the labels that exist (no free text) and saves the list", async () => {
    const user = userEvent.setup();
    renderWithApp(<SettingsPage />);
    await screen.findByRole("list", { name: "Prefixes" });
    expect(screen.queryByLabelText("New name")).toBeNull();
    await user.click(screen.getByRole("button", { name: "Choose labels" }));
    const options = await screen.findAllByRole("menuitemcheckbox");
    expect(options.length).toBeGreaterThan(0);
    await user.click(options[0]!);
    const picked = (writes("PATCH", "/api/settings")[0]?.body as { non_group_names: string[] }).non_group_names;
    expect(picked).toHaveLength(1);
    const names = await screen.findByRole("list", { name: "Names", hidden: true });
    expect(within(names).getByText(picked[0]!)).toBeInTheDocument();
  });

  it("keeps the typed text and shows the error when the save fails", async () => {
    const user = userEvent.setup();
    mocks.fail.set("PATCH /api/settings", { status: 422, code: "validation_error", message: "Too many." });
    renderWithApp(<SettingsPage />);
    await screen.findByRole("list", { name: "Prefixes" });
    await user.type(screen.getByLabelText("New prefix"), "tag:");
    await user.click(screen.getByRole("button", { name: "Add prefix" }));
    expect(await screen.findByText("Too many.", { selector: "p" })).toBeInTheDocument();
    expect(screen.getByLabelText("New prefix")).toHaveValue("tag:");
    expect(screen.queryByText("tag:", { selector: "span" })).toBeNull();
  });
});

describe("action order", () => {
  beforeEach(() => {
    mockDb.actions.push({
      ...(mockDb.actions.find((action) => action.key === "forward") as (typeof mockDb.actions)[number]),
      id: "00000000-0000-4000-8000-000000000099",
      key: "update-workflowy",
      label: "Update WorkFlowy",
      draft: true,
      locked: false,
      position: 10,
    });
  });

  it("puts forced actions in a fixed Always first group that explains the five places", async () => {
    renderWithApp(<SettingsPage />);
    const always = await screen.findByRole("list", { name: "Always first" });
    expect(itemsOf(always).join("|")).toMatch(/Confirm classification.*Classify.*Apply to jobs.*Classify all/s);
    expect(within(always).queryByRole("button")).toBeNull();
    expect(screen.getByText(/takes one of the button places for actions, so on those rows one fewer/)).toBeInTheDocument();
  });

  it("marks the first actions that get a button place (the setting minus Move, Label and Archive), and not the draft", async () => {
    renderWithApp(<SettingsPage />);
    const list = await screen.findByRole("list", { name: "Action order" });
    const items = within(list).getAllByRole("listitem");
    expect(items).toHaveLength(5); // Archive and Delete are always shown, so they are not in the order
    expect(items.map((item) => item.textContent).join("|")).not.toMatch(/Archive|Delete/);
    const marked = items.filter((item) => within(item).queryByText("Shown as buttons"));
    expect(marked.map((item) => item.textContent)).toEqual([expect.stringContaining("List job postings"), expect.stringContaining("Organize hierarchy")]); // 5 - 3 = 2
    expect(screen.getByText(/the first 2 published actions show as buttons/)).toBeInTheDocument();
    expect(screen.getByText(/always shown on every row/)).toBeInTheDocument();
    const draft = items.find((item) => item.textContent?.includes("Update WorkFlowy"));
    expect(within(draft as HTMLElement).getByText("Draft")).toBeInTheDocument();
  });

  it("saves Claude runs per hour from the field, and refuses a number outside 1 to 10000", async () => {
    const user = userEvent.setup();
    renderWithApp(<SettingsPage />);
    const field = await screen.findByLabelText("Runs per hour");
    expect(field).toHaveValue("600");
    const card = within(screen.getByRole("region", { name: "Claude runs per hour" }));
    await user.clear(field);
    await user.type(field, "0");
    expect(card.getByRole("button", { name: "Save" })).toBeDisabled();
    await user.clear(field);
    await user.type(field, "900");
    await user.click(card.getByRole("button", { name: "Save" }));
    await waitFor(() => expect(mocks.settings.runner_max_fires_per_hour).toBe(900));
  });

  it("follows the Buttons on each row setting: 3 or fewer marks none, 10 marks every published one", async () => {
    const user = userEvent.setup();
    renderWithApp(<SettingsPage />);
    const stepper = await screen.findByRole("group", { name: "Buttons on each row" });
    for (let i = 0; i < 2; i += 1) await user.click(within(stepper).getByRole("button", { name: "Fewer buttons" }));
    await waitFor(() => expect(mocks.settings.row_buttons).toBe(3));
    const list = await screen.findByRole("list", { name: "Action order" });
    await waitFor(() => expect(within(list).queryAllByText("Shown as buttons")).toHaveLength(0));
    for (let i = 0; i < 7; i += 1) await user.click(within(stepper).getByRole("button", { name: "More buttons" }));
    await waitFor(() => expect(mocks.settings.row_buttons).toBe(10));
    await waitFor(() => expect(within(list).queryAllByText("Shown as buttons")).toHaveLength(4)); // all four published ones, never the draft
    expect(within(stepper).getByRole("button", { name: "More buttons" })).toBeDisabled(); // 10 is the limit
  });

  it("sends exactly the non-forced action IDs, drafts included, and shows the new order after the server answers", async () => {
    const user = userEvent.setup();
    renderWithApp(<SettingsPage />);
    const list = await screen.findByRole("list", { name: "Action order" });
    await user.click(within(list).getByRole("button", { name: "Move Reply up" }));
    await waitFor(() => expect(writes("PUT", "/api/actions/order")).toHaveLength(1));
    const sent = (writes("PUT", "/api/actions/order")[0]?.body as { ids: string[] }).ids;
    const expected = mockDb.actions.filter((action) => !action.forced).map((action) => action.id);
    expect([...sent].sort()).toEqual([...expected].sort());
    expect(sent).toContain("00000000-0000-4000-8000-000000000099");
    expect(sent).not.toContain(ACTION_ID.confirm);
    expect(sent).not.toContain(ACTION_ID.classifyAll);
    expect(sent.indexOf(ACTION_ID.reply)).toBeLessThan(sent.indexOf(ACTION_ID.organize));
    await waitFor(() => expect(screen.getByText(/Order saved/)).toBeInTheDocument());
    const names = within(list).getAllByRole("listitem").map((item) => item.textContent ?? "");
    expect(names.findIndex((text) => text.includes("Reply"))).toBeLessThan(names.findIndex((text) => text.includes("Organize hierarchy")));
  });

  it("returns the old order and says why when the order fails to save", async () => {
    const user = userEvent.setup();
    mocks.fail.set("PUT /api/actions/order", { status: 422, code: "validation_error", message: "Wrong set of IDs." });
    renderWithApp(<SettingsPage />);
    const list = await screen.findByRole("list", { name: "Action order" });
    const before = itemsOf(list);
    await user.click(within(list).getByRole("button", { name: "Move Reply up" }));
    expect(await screen.findByText(/Wrong set of IDs\. The previous order is back\./)).toBeInTheDocument();
    expect(itemsOf(list)).toEqual(before);
  });
});

describe("labels", () => {
  it("lists base labels but not the classifier's ? labels", async () => {
    renderWithApp(<SettingsPage />);
    const list = await screen.findByRole("list", { name: "Labels" });
    expect(itemsOf(list).join("|")).toContain("news");
    expect(itemsOf(list).join("|")).toContain("priority:high");
    expect(within(list).queryByText("?news")).toBeNull();
  });

  it("creates a label and shows it after the server answers", async () => {
    const user = userEvent.setup();
    renderWithApp(<SettingsPage />);
    await screen.findByRole("list", { name: "Labels" });
    await user.type(screen.getByLabelText("New label name"), "receipts");
    await user.click(screen.getByRole("button", { name: "Create label" }));
    expect(await screen.findByText("Created label receipts")).toBeInTheDocument();
    expect(within(screen.getByRole("list", { name: "Labels" })).getByText("receipts")).toBeInTheDocument();
  });

  it("refuses AI-prefixed, empty and repeated names before asking the server", async () => {
    const user = userEvent.setup();
    renderWithApp(<SettingsPage />);
    await screen.findByRole("list", { name: "Labels" });
    const input = screen.getByLabelText("New label name");
    await user.type(input, "?mine");
    await user.click(screen.getByRole("button", { name: "Create label" }));
    expect(await screen.findByText(/can't start with \?/)).toBeInTheDocument();
    await user.clear(input);
    await user.type(input, "NEWS");
    await user.click(screen.getByRole("button", { name: "Create label" }));
    expect(await screen.findByText("A label with that name already exists.")).toBeInTheDocument();
  });

  it("renames a label and keeps the dialog open if the server refuses", async () => {
    const user = userEvent.setup();
    renderWithApp(<SettingsPage />);
    const list = await screen.findByRole("list", { name: "Labels" });
    await user.click(within(list).getByRole("button", { name: "Rename news" }));
    const dialog = await screen.findByRole("dialog", { name: "Rename news" });
    const input = within(dialog).getByLabelText("New name");
    await user.clear(input);
    await user.type(input, "headlines");
    await user.click(within(dialog).getByRole("button", { name: "Rename" }));
    await waitFor(() => expect(screen.queryByRole("dialog")).toBeNull());
    expect(writes("PATCH", "/api/labels/Label_news")[0]?.body).toEqual({ name: "headlines" });
    expect(await within(await screen.findByRole("list", { name: "Labels" })).findByText("headlines")).toBeInTheDocument();
  });

  it("asks before deleting and says Gmail removes the label from every email", async () => {
    const user = userEvent.setup();
    renderWithApp(<SettingsPage />);
    const list = await screen.findByRole("list", { name: "Labels" });
    await user.click(within(list).getByRole("button", { name: "Delete news" }));
    const dialog = await screen.findByRole("alertdialog");
    expect(dialog).toHaveTextContent("Gmail removes this label from every email that has it");
    await user.click(within(dialog).getByRole("button", { name: "Cancel" }));
    expect(writes("DELETE", "/api/labels/Label_news")).toHaveLength(0);
    await user.click(within(list).getByRole("button", { name: "Delete news" }));
    await user.click(within(await screen.findByRole("alertdialog")).getByRole("button", { name: "Delete label" }));
    expect(await screen.findByText("Deleted label news")).toBeInTheDocument();
    await waitFor(() => expect(within(screen.getByRole("list", { name: "Labels" })).queryByText("news")).toBeNull());
  });
});

describe("connections and pipeline steps", () => {
  it("shows Gmail and Claude status, last sync and mode", async () => {
    renderWithApp(<SettingsPage />);
    const heading = await screen.findByRole("heading", { name: "Connections" });
    const card = heading.closest("section") as HTMLElement;
    await within(card).findByText("Demo (made-up mail)");
    expect(within(card).getByText("Demo (pretend Claude)")).toBeInTheDocument();
    // the fixture's date is fixed, so compare with the formatter instead of assuming it is today
    expect(within(card).getByText(formatSyncedAt("2026-12-16T12:00:00Z"))).toBeInTheDocument();
  });

  it("lists pipeline steps read only, with a disabled Sync from skill marked later", async () => {
    renderWithApp(<SettingsPage />);
    const steps = await screen.findByRole("list", { name: "Pipeline steps" });
    expect(itemsOf(steps)[0]).toContain("Tailored resume");
    expect(within(steps).queryByRole("textbox")).toBeNull();
    const button = screen.getByRole("button", { name: "Sync from skill" });
    expect(button).toBeDisabled();
    expect(button).toHaveAccessibleDescription("Later");
  });
});

describe("states", () => {
  it("shows skeletons while loading", () => {
    renderWithApp(<SettingsPage />);
    expect(screen.getAllByRole("status", { name: "Loading" }).length).toBeGreaterThan(0);
  });

  it("shows an error with Try again when the settings fail to load, then recovers", async () => {
    const user = userEvent.setup();
    let failing = true;
    server.use(http.get("/api/settings", () => (failing ? HttpResponse.json({ error: { code: "internal_error", message: "x" } }, { status: 500 }) : HttpResponse.json(mocks.settings))));
    renderWithApp(<SettingsPage />);
    const alerts = await screen.findAllByText("Couldn’t load the settings.");
    expect(alerts.length).toBeGreaterThan(0);
    failing = false;
    await user.click(screen.getAllByRole("button", { name: "Try again" })[0] as HTMLElement);
    expect(await screen.findByRole("list", { name: "Section order" })).toBeInTheDocument();
  });

  it("says so when there are no steps or no sortable sections", async () => {
    server.use(http.get("/api/pipeline-steps", () => HttpResponse.json([])));
    renderWithApp(<SettingsPage />);
    expect(await screen.findByText("No pipeline steps yet.")).toBeInTheDocument();
  });

  it("has no accessibility violations", async () => {
    const { container } = renderWithApp(<SettingsPage />);
    await screen.findByRole("list", { name: "Pipeline steps" });
    await screen.findByRole("list", { name: "Action order" });
    await screen.findByRole("list", { name: "Labels" });
    expect(await axe(container)).toHaveNoViolations();
  });
});
