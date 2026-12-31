import { act, screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { http, HttpResponse } from "msw";
import { axe } from "vitest-axe";
import { beforeAll, beforeEach, describe, expect, it } from "vitest";
import { ACTION_ID, makeRun } from "@/mocks/fixtures";
import { mockDb } from "@/mocks/handlers";
import { server } from "@/mocks/server";
import { installDomPolyfills, renderWithApp } from "@/mocks/test-utils";
import { installPageMocks, type PageMocks } from "@/features/settings/mock-api";
import { ActionsPage } from "./ActionsPage";
import { validate } from "./ActionForm";

beforeAll(installDomPolyfills);

let mocks: PageMocks;
const DRAFT_ID = "00000000-0000-4000-8000-000000000098";
const DRAFT_NO_SKILL_ID = "00000000-0000-4000-8000-000000000097";
const MINE_ID = "00000000-0000-4000-8000-000000000096";

beforeEach(() => {
  mocks = installPageMocks();
  const base = mockDb.actions.find((action) => action.key === "list-job-postings") as (typeof mockDb.actions)[number];
  mockDb.actions.push(
    { ...base, id: DRAFT_ID, key: "update-workflowy", label: "Update WorkFlowy", skill: "update-workflowy", draft: true, visibility: { type: "all" }, position: 20 },
    { ...base, id: DRAFT_NO_SKILL_ID, key: "propose-workflowy-update", label: "Propose WorkFlowy update", skill: null, draft: true, visibility: { type: "all" }, position: 21 },
    { ...base, id: MINE_ID, key: null, label: "Summarize", icon: "file-text", skill: "summarize", extra_prompt: "Keep it short.", input_mode: "full_thread", visibility: { type: "uncategorized" }, position: 22 },
  );
});

const writes = (method: string, path: string) => mocks.calls.filter((call) => call.method === method && call.path === path);
const rowFor = async (label: string) => (await screen.findByRole("button", { name: `Edit ${label}` })).closest("li") as HTMLElement;

function holdWrites() {
  let release!: () => void;
  mocks.gate = new Promise<void>((resolve) => (release = resolve));
  return () => {
    mocks.gate = null;
    release();
  };
}

describe("the list", () => {
  it("shows order, icon, label, skill, where it shows, and Locked and Draft badges", async () => {
    renderWithApp(<ActionsPage />);
    const organize = await rowFor("Organize hierarchy");
    expect(within(organize).getByText("Locked")).toBeInTheDocument();
    expect(organize).toHaveTextContent("Everywhere");
    // Archive and Delete are fixed row buttons, never listed as actions to order
    expect(screen.queryByRole("button", { name: "Edit Archive" })).toBeNull();
    expect(screen.queryByRole("button", { name: "Edit Delete" })).toBeNull();
    expect(screen.getByText(/Move to group, Label, Archive and Delete are always shown/)).toBeInTheDocument();

    const classify = await rowFor("Classify");
    expect(classify).toHaveTextContent("First");
    expect(classify).toHaveTextContent("classify-emails");
    expect(classify).toHaveTextContent("Uncategorized only");

    const apply = await rowFor("Apply to jobs");
    expect(apply).toHaveTextContent("Labels starting with “job”");

    const draft = await rowFor("Update WorkFlowy");
    expect(within(draft).getByText("Draft")).toBeInTheDocument();
    expect(within(draft).queryByText("Locked")).toBeNull();

    const mine = await rowFor("Summarize");
    expect(mine).toHaveTextContent("summarize");
    expect(mine).toHaveTextContent("Order: 7");
    expect(mine.querySelector("svg")).not.toBeNull();
  });

  it("points to Settings for the order", async () => {
    renderWithApp(<ActionsPage />);
    expect(await screen.findByRole("link", { name: "Settings" })).toHaveAttribute("href", "/settings");
  });

  it("shows loading, error with retry, and empty states", async () => {
    const user = userEvent.setup();
    let mode: "error" | "empty" = "error";
    server.use(
      http.get("/api/actions", () => (mode === "error" ? HttpResponse.json({ error: { code: "internal_error", message: "x" } }, { status: 500 }) : HttpResponse.json([]))),
    );
    renderWithApp(<ActionsPage />);
    expect(screen.getByRole("status", { name: "Loading" })).toBeInTheDocument();
    expect(await screen.findByText("Couldn’t load the actions.")).toBeInTheDocument();
    mode = "empty";
    await user.click(screen.getByRole("button", { name: "Try again" }));
    expect(await screen.findByText(/No actions yet/)).toBeInTheDocument();
  });
});

describe("locked actions", () => {
  it("disables Edit with a reason a keyboard and a screen reader can reach", async () => {
    const user = userEvent.setup();
    renderWithApp(<ActionsPage />);
    const row = await rowFor("Reply");
    const edit = within(row).getByRole("button", { name: "Edit Reply" });
    expect(edit).toHaveAttribute("aria-disabled", "true");
    expect(edit).toHaveAccessibleDescription("Built in actions can't be edited.");
    // Reachable by Tab (not a disabled element), and the reason shows on focus, not only on hover.
    await user.tab();
    let focused = document.activeElement;
    while (focused && focused !== edit && focused !== document.body) {
      await user.tab();
      if (document.activeElement === focused) break;
      focused = document.activeElement;
    }
    expect(edit).toHaveFocus();
    expect(await screen.findByRole("tooltip")).toHaveTextContent("Built in actions can't be edited.");
    await user.click(edit);
    expect(screen.queryByRole("dialog")).toBeNull();
  });

  it("cannot be deleted, and says why", async () => {
    const user = userEvent.setup();
    renderWithApp(<ActionsPage />);
    const row = await rowFor("Reply");
    const del = within(row).getByRole("button", { name: "Delete Reply" });
    expect(del).toHaveAttribute("aria-disabled", "true");
    expect(del).toHaveAccessibleDescription("Built in actions can't be deleted.");
    await user.click(del);
    expect(screen.queryByRole("alertdialog")).toBeNull();
    expect(writes("DELETE", `/api/actions/${ACTION_ID.reply}`)).toHaveLength(0);
  });
});

describe("delete", () => {
  it("asks first, and removes the action only after the server confirms", async () => {
    const user = userEvent.setup();
    renderWithApp(<ActionsPage />);
    const row = await rowFor("Summarize");
    await user.click(within(row).getByRole("button", { name: "Delete Summarize" }));
    const dialog = await screen.findByRole("alertdialog");
    await user.click(within(dialog).getByRole("button", { name: "Cancel" }));
    expect(writes("DELETE", `/api/actions/${MINE_ID}`)).toHaveLength(0);
    expect(screen.getByText("Summarize")).toBeInTheDocument();

    await user.click(within(row).getByRole("button", { name: "Delete Summarize" }));
    await user.click(within(await screen.findByRole("alertdialog")).getByRole("button", { name: "Delete action" }));
    expect(await screen.findByText("Deleted Summarize")).toBeInTheDocument();
    await waitFor(() => expect(screen.queryByRole("button", { name: "Edit Summarize" })).toBeNull());
  });

  it("keeps the action and shows the error when the server refuses", async () => {
    const user = userEvent.setup();
    mocks.fail.set(`DELETE /api/actions/${MINE_ID}`, { status: 500, code: "internal_error", message: "Not now." });
    renderWithApp(<ActionsPage />);
    const row = await rowFor("Summarize");
    await user.click(within(row).getByRole("button", { name: "Delete Summarize" }));
    await user.click(within(await screen.findByRole("alertdialog")).getByRole("button", { name: "Delete action" }));
    expect(await screen.findByText("Not now.")).toBeInTheDocument();
    expect(screen.queryByText("Deleted Summarize")).toBeNull();
    expect(screen.getByRole("button", { name: "Edit Summarize" })).toBeInTheDocument();
  });
});

describe("publish", () => {
  it("publishes a draft that has a skill, and says so after the server answers", async () => {
    const user = userEvent.setup();
    renderWithApp(<ActionsPage />);
    const row = await rowFor("Update WorkFlowy");
    await user.click(within(row).getByRole("button", { name: "Publish Update WorkFlowy" }));
    expect(await screen.findByText("Published Update WorkFlowy")).toBeInTheDocument();
    expect(writes("PATCH", `/api/actions/${DRAFT_ID}`)[0]?.body).toEqual({ draft: false });
    await waitFor(() => expect(within(row).queryByText("Draft")).toBeNull());
  });

  it("cannot publish a draft with no skill, and says why", async () => {
    const user = userEvent.setup();
    renderWithApp(<ActionsPage />);
    const row = await rowFor("Propose WorkFlowy update");
    const publish = within(row).getByRole("button", { name: "Publish Propose WorkFlowy update" });
    expect(publish).toHaveAttribute("aria-disabled", "true");
    expect(publish).toHaveAccessibleDescription(/Pick a skill first/);
    await user.click(publish);
    expect(writes("PATCH", `/api/actions/${DRAFT_NO_SKILL_ID}`)).toHaveLength(0);
    expect(within(row).getByText("No skill yet")).toBeInTheDocument();
  });
});

describe("the form", () => {
  it("validates before asking the server", () => {
    const base = { label: "", icon: "sparkles", skill: "", extra: "", mode: "last_message" as const, where: "all" as const, prefix: "", draft: false, together: true };
    expect(validate(base)).toEqual({ label: "Give the action a label.", skill: "Pick a skill, or turn on Draft to finish this later." });
    expect(validate({ ...base, label: "x", draft: true })).toEqual({});
    expect(validate({ ...base, label: "x", skill: "s", where: "label_prefix" })).toEqual({ prefix: "Type the text the label names start with." });
    expect(validate({ ...base, label: "x".repeat(61), skill: "s" }).label).toMatch(/60/);
  });

  it("creates an action with every field, and closes only after the server saves", async () => {
    const user = userEvent.setup();
    const release = holdWrites();
    renderWithApp(<ActionsPage />);
    await user.click(await screen.findByRole("button", { name: "New action" }));
    const dialog = await screen.findByRole("dialog", { name: "New action" });

    await user.type(within(dialog).getByLabelText("Label"), "  Ask for a quote ");
    await user.type(within(dialog).getByLabelText("Search icons"), "rocket");
    expect(within(dialog).queryByRole("button", { name: "Archive" })).toBeNull();
    await user.click(within(dialog).getByRole("button", { name: "Rocket" }));
    expect(within(dialog).getByRole("button", { name: "Rocket" })).toHaveAttribute("aria-pressed", "true");
    expect(within(dialog).getByText("Selected:", { exact: false })).toHaveTextContent("Rocket");

    await user.type(within(dialog).getByRole("combobox", { name: "Skill" }), "update");
    await user.click(await within(dialog).findByRole("option", { name: /update-workflowy/ }));
    expect(within(dialog).getByRole("combobox", { name: "Skill" })).toHaveValue("update-workflowy");

    await user.type(within(dialog).getByLabelText(/Extra instructions/), "Be brief.");
    await user.click(within(dialog).getByRole("radio", { name: /Full thread/ }));
    expect(within(dialog).getByText(/Claude gets every message/)).toBeInTheDocument();
    await user.click(within(dialog).getByRole("radio", { name: /Labels starting with some text/ }));
    await user.type(within(dialog).getByLabelText("Label starts with"), "job");

    await user.click(within(dialog).getByRole("button", { name: "Create action" }));
    await waitFor(() => expect(writes("POST", "/api/actions")).toHaveLength(1));
    // Not done until the server answers: the dialog is still open and nothing says "Created".
    expect(screen.getByRole("dialog", { name: "New action" })).toBeInTheDocument();
    expect(screen.queryByText(/^Created/)).toBeNull();
    await act(async () => release());
    expect(await screen.findByText("Created Ask for a quote")).toBeInTheDocument();
    await waitFor(() => expect(screen.queryByRole("dialog")).toBeNull());
    expect(writes("POST", "/api/actions")[0]?.body).toEqual({
      label: "Ask for a quote",
      icon: "rocket",
      skill: "update-workflowy",
      together: true,
      extra_prompt: "Be brief.",
      input_mode: "full_thread",
      visibility: { type: "label_prefix", prefix: "job" },
      draft: false,
    });
    expect(await rowFor("Ask for a quote")).toBeInTheDocument();
  });

  it("shows errors, focuses the first one, and sends nothing", async () => {
    const user = userEvent.setup();
    renderWithApp(<ActionsPage />);
    await user.click(await screen.findByRole("button", { name: "New action" }));
    const dialog = await screen.findByRole("dialog");
    await user.click(within(dialog).getByRole("button", { name: "Create action" }));
    expect(await within(dialog).findByText("Give the action a label.")).toBeInTheDocument();
    expect(within(dialog).getByText(/Pick a skill, or turn on Draft/)).toBeInTheDocument();
    expect(within(dialog).getByLabelText("Label")).toHaveFocus();
    expect(within(dialog).getByLabelText("Label")).toHaveAccessibleDescription("Give the action a label.");
    expect(writes("POST", "/api/actions")).toHaveLength(0);
  });

  it("saves a draft with no skill, using the Draft switch", async () => {
    const user = userEvent.setup();
    renderWithApp(<ActionsPage />);
    await user.click(await screen.findByRole("button", { name: "New action" }));
    const dialog = await screen.findByRole("dialog");
    await user.type(within(dialog).getByLabelText("Label"), "Later");
    const draft = within(dialog).getByRole("switch", { name: "Draft" });
    expect(draft).not.toBeChecked();
    await user.click(draft);
    expect(draft).toBeChecked();
    await user.click(within(dialog).getByRole("button", { name: "Create action" }));
    await waitFor(() => expect(writes("POST", "/api/actions")).toHaveLength(1));
    expect(writes("POST", "/api/actions")[0]?.body).toMatchObject({ skill: null, draft: true, visibility: { type: "all" }, input_mode: "last_message" });
  });

  it("edits an action with its values filled in, and sends the changes", async () => {
    const user = userEvent.setup();
    renderWithApp(<ActionsPage />);
    const row = await rowFor("Summarize");
    await user.click(within(row).getByRole("button", { name: "Edit Summarize" }));
    const dialog = await screen.findByRole("dialog", { name: "Edit Summarize" });
    expect(within(dialog).getByLabelText("Label")).toHaveValue("Summarize");
    expect(within(dialog).getByRole("combobox", { name: "Skill" })).toHaveValue("summarize");
    expect(within(dialog).getByLabelText(/Extra instructions/)).toHaveValue("Keep it short.");
    expect(within(dialog).getByRole("radio", { name: /Full thread/ })).toBeChecked();
    expect(within(dialog).getByRole("radio", { name: /Uncategorized only/ })).toBeChecked();
    expect(within(dialog).getByRole("button", { name: "File Text" })).toHaveAttribute("aria-pressed", "true");
    const label = within(dialog).getByLabelText("Label");
    await user.clear(label);
    await user.type(label, "Summary");
    await user.click(within(dialog).getByRole("button", { name: "Save changes" }));
    expect(await screen.findByText("Saved Summary")).toBeInTheDocument();
    expect(writes("PATCH", `/api/actions/${MINE_ID}`)[0]?.body).toMatchObject({ label: "Summary", skill: "summarize", input_mode: "full_thread" });
    expect(await rowFor("Summary")).toBeInTheDocument();
  });

  it("stays open with what was typed when the server refuses", async () => {
    const user = userEvent.setup();
    mocks.fail.set("POST /api/actions", { status: 422, code: "validation_error", message: "That skill is unknown." });
    renderWithApp(<ActionsPage />);
    await user.click(await screen.findByRole("button", { name: "New action" }));
    const dialog = await screen.findByRole("dialog");
    await user.type(within(dialog).getByLabelText("Label"), "Mine");
    await user.type(within(dialog).getByRole("combobox", { name: "Skill" }), "typed-skill");
    await user.click(within(dialog).getByRole("button", { name: "Create action" }));
    expect(await screen.findByText("That skill is unknown.")).toBeInTheDocument();
    expect(screen.getByRole("dialog")).toBeInTheDocument();
    expect(within(dialog).getByLabelText("Label")).toHaveValue("Mine");
    expect(screen.queryByText("Created Mine")).toBeNull();
  });
});

describe("skill combo box", () => {
  async function openForm() {
    const user = userEvent.setup();
    renderWithApp(<ActionsPage />);
    await user.click(await screen.findByRole("button", { name: "New action" }));
    const dialog = await screen.findByRole("dialog");
    return { user, dialog, box: within(dialog).getByRole("combobox", { name: "Skill" }) };
  }

  it("lists suggestions from the API on focus, with their source", async () => {
    const { user, dialog, box } = await openForm();
    await user.click(box);
    const list = await within(dialog).findByRole("listbox", { name: "Suggested skills" });
    expect(within(list).getAllByRole("option")).toHaveLength(2);
    expect(list).toHaveTextContent("Default");
    expect(list).toHaveTextContent("From Claude");
    expect(box).toHaveAttribute("aria-expanded", "true");
  });

  it("works with arrow keys and Enter, and keeps free text", async () => {
    const { user, dialog, box } = await openForm();
    await user.click(box);
    await user.keyboard("{ArrowDown}{ArrowDown}");
    expect(box.getAttribute("aria-activedescendant")).toBe(within(dialog).getAllByRole("option")[1]?.id);
    await user.keyboard("{Enter}");
    expect(box).toHaveValue("update-workflowy");
    await user.clear(box);
    await user.type(box, "my-new-skill");
    expect(within(dialog).queryByRole("listbox")).toBeNull();
    expect(box).toHaveValue("my-new-skill");
    expect(box).toHaveAttribute("aria-expanded", "false");
  });

  it("filters suggestions as you type", async () => {
    const { user, dialog, box } = await openForm();
    await user.type(box, "classify");
    expect(within(dialog).getAllByRole("option")).toHaveLength(1);
  });

  it("still lets you type when the suggestions fail to load", async () => {
    server.use(http.get("/api/skills", () => HttpResponse.json({ error: { code: "internal_error", message: "x" } }, { status: 500 })));
    const { user, dialog, box } = await openForm();
    await user.type(box, "free-text");
    expect(box).toHaveValue("free-text");
    expect(await within(dialog).findByText(/Couldn’t load the suggestions/)).toBeInTheDocument();
  });
});

describe("refresh skills", () => {
  async function openForm() {
    const user = userEvent.setup();
    renderWithApp(<ActionsPage />);
    await user.click(await screen.findByRole("button", { name: "New action" }));
    return { user, dialog: await screen.findByRole("dialog") };
  }

  it("starts a run, shows its progress, and reloads the list when it finishes", async () => {
    const { user, dialog } = await openForm();
    const before = mocks.calls.length;
    await user.click(await within(dialog).findByRole("button", { name: "Refresh skills" }));
    await waitFor(() => expect(writes("POST", "/api/skills/refresh")).toHaveLength(1));
    expect(mocks.calls.length).toBe(before + 1);
    expect(await within(dialog).findByRole("progressbar", { name: "Refreshing skills" })).toBeInTheDocument();
    expect(within(dialog).getByText(/Refreshing skills: Working/)).toBeInTheDocument();

    mocks.skills = { ...mocks.skills, skills: [...mocks.skills.skills, { name: "brand-new", description: "Fresh", source: "runner" }] };
    const run = mockDb.runs.find((candidate) => candidate.id === "run_next");
    if (run) Object.assign(run, makeRun({ ...run, status: "completed", finished_at: "2026-12-16T12:01:00Z" }));
    await within(dialog).findByText(/Refreshing skills: Done/, undefined, { timeout: 5000 });
    await user.click(within(dialog).getByRole("combobox", { name: "Skill" }));
    expect(await within(dialog).findByRole("option", { name: /brand-new/ })).toBeInTheDocument();
  }, 15000);

  it("explains why it is off when Claude isn't connected, and does nothing on click", async () => {
    mockDb.status = { ...mockDb.status, runner: { state: "not_connected", delivery: "callback" } };
    const { user, dialog } = await openForm();
    const button = await within(dialog).findByRole("button", { name: "Refresh skills" });
    await waitFor(() => expect(button).toHaveAttribute("aria-disabled", "true"));
    expect(button).toHaveAccessibleDescription(/Claude isn't connected, so the list can't be refreshed/);
    expect(within(dialog).getByText(/you can type any skill name/)).toBeVisible();
    await user.click(button);
    expect(writes("POST", "/api/skills/refresh")).toHaveLength(0);
    // The other two sources still work.
    await user.click(within(dialog).getByRole("combobox", { name: "Skill" }));
    expect(await within(dialog).findAllByRole("option")).toHaveLength(2);
  });

  it("shows the failure when the run fails", async () => {
    mocks.nextRun = makeRun({ id: "run_bad", action_id: null, kind: "list_skills", skill: null, thread_ids: [], status: "failed", error: { code: "runner_unavailable", message: "Claude did not answer." } });
    const { user, dialog } = await openForm();
    await user.click(await within(dialog).findByRole("button", { name: "Refresh skills" }));
    expect(await within(dialog).findByText(/Refreshing skills: Failed. Claude did not answer\./)).toBeInTheDocument();
  });
});

describe("icon picker", () => {
  it("says when nothing matches the search", async () => {
    const user = userEvent.setup();
    renderWithApp(<ActionsPage />);
    await user.click(await screen.findByRole("button", { name: "New action" }));
    const dialog = await screen.findByRole("dialog");
    await user.type(within(dialog).getByLabelText("Search icons"), "zzzz");
    expect(within(dialog).getByText(/No icons match/)).toBeInTheDocument();
    expect(within(dialog).queryByRole("group", { name: "Icons" })).toBeNull();
  });
});

describe("accessibility", () => {
  it("has no violations on the page", async () => {
    const { container } = renderWithApp(<ActionsPage />);
    await rowFor("Reply");
    expect(await axe(container)).toHaveNoViolations();
  });

  it("has no violations in the open form", async () => {
    const user = userEvent.setup();
    renderWithApp(<ActionsPage />);
    await user.click(await screen.findByRole("button", { name: "New action" }));
    const dialog = await screen.findByRole("dialog");
    await user.click(within(dialog).getByRole("combobox", { name: "Skill" }));
    await within(dialog).findByRole("listbox");
    expect(await axe(dialog)).toHaveNoViolations();
  });
});
