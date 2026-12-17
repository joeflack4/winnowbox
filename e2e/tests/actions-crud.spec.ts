import { expect, test } from "../helpers/app";
import { rowButtonNames, openPage, row, section, toasts } from "../helpers/ui";

type Page = import("@playwright/test").Page;

const actionItem = (page: Page, label: string) => page.getByTestId("actions-list").getByRole("listitem").filter({ has: page.getByRole("button", { name: `Edit ${label}` }) });

async function createAction(page: Page, fields: { label: string; skill: string; extra?: string; where?: "Everywhere" | "Uncategorized only" | "Labels starting with some text"; prefix?: string; draft?: boolean }) {
  await page.getByRole("button", { name: "New action" }).click();
  const dialog = page.getByRole("dialog", { name: "New action" });
  await dialog.getByLabel("Label", { exact: true }).fill(fields.label);
  await dialog.getByRole("combobox", { name: "Skill" }).fill(fields.skill);
  if (fields.extra) await dialog.getByLabel("Extra instructions (optional)").fill(fields.extra);
  if (fields.where) await dialog.getByRole("radio", { name: new RegExp(`^${fields.where}`) }).check();
  if (fields.prefix) await dialog.getByRole("textbox", { name: "Label starts with" }).fill(fields.prefix);
  if (fields.draft) await dialog.getByRole("switch", { name: "Draft" }).click();
  await dialog.getByRole("button", { name: "Create action" }).click();
  return dialog;
}

test.beforeEach(async ({ page }) => {
  await openPage(page, "Actions");
});

test("the list shows every action in order, with Locked and Draft marked", async ({ page }) => {
  const list = page.getByTestId("actions-list");
  await expect(list.getByRole("listitem")).toHaveCount(10); // Archive and Delete are fixed row buttons, not actions
  await expect(actionItem(page, "List job postings")).not.toContainText("Locked");
  await expect(actionItem(page, "Organize hierarchy")).toContainText("Locked");
  await expect(page.getByRole("button", { name: "Edit Archive" })).toHaveCount(0);
  await expect(page.getByText(/Move to group, Label, Archive and Delete are always shown/)).toBeVisible();
  await expect(actionItem(page, "Update WorkFlowy")).toContainText("Draft");
  // the forced ones come first and say so
  await expect(list.getByRole("listitem").first()).toContainText("Confirm classification");
  await expect(list.getByRole("listitem").first()).toContainText("First");
  // two sections: what the app does itself, and what runs a Claude skill
  const general = page.getByTestId("general-actions");
  const ai = page.getByTestId("ai-skill-actions");
  await expect(general.getByRole("heading", { name: "General actions" })).toBeVisible();
  await expect(ai.getByRole("heading", { name: "AI skill actions" })).toBeVisible();
  await expect(general).toContainText("Confirm classification");
  await expect(general).toContainText("Reply");
  await expect(general).not.toContainText("Classify all");
  await expect(ai).toContainText("Classify all");
  await expect(ai).toContainText("Apply to jobs");
  await expect(ai).not.toContainText("Reply");
});

test("a locked action's Edit and Delete are disabled and say why", async ({ page }) => {
  const reply = actionItem(page, "Reply");
  await expect(reply.getByRole("button", { name: "Edit Reply" })).toBeDisabled();
  await expect(reply.getByRole("button", { name: "Delete Reply" })).toBeDisabled();
  await expect(reply).toContainText("Built in actions can't be edited.");
  await expect(reply).toContainText("Built in actions can't be deleted.");
  for (const label of ["Confirm classification", "Classify", "Apply to jobs", "Classify all", "Organize hierarchy", "Reply", "Forward"]) {
    await expect(page.getByRole("button", { name: `Edit ${label}`, exact: true })).toBeDisabled();
  }
});

test("create an action: it is saved, listed, and shows on the rows", async ({ page }) => {
  await createAction(page, { label: "Summarize", skill: "summarize-email", extra: "Keep it to three lines." });
  await expect(toasts(page)).toContainText("Created Summarize");
  const item = actionItem(page, "Summarize");
  await expect(item).toContainText("summarize-email");
  await expect(item).toContainText("Everywhere");
  await expect(item).not.toContainText("Locked");
  // last in the owner's order, so on a row it is in the ellipsis menu
  await openPage(page, "Inbox");
  const lunch = row(section(page, "Uncategorized"), "Lunch on Thursday?");
  await lunch.getByRole("button", { name: "More actions" }).click();
  await expect(page.getByRole("menuitem", { name: "Summarize" })).toBeVisible();
});

test("the new action becomes a button once the owner moves it up, and a click starts a run", async ({ page, hooks }) => {
  await hooks.freezeClock();
  await createAction(page, { label: "Summarize", skill: "summarize-email" });
  await expect(toasts(page)).toContainText("Created Summarize");
  await openPage(page, "Settings");
  for (let i = 0; i < 6; i++) await page.getByRole("button", { name: "Move Summarize up" }).click();
  await expect(page.getByRole("list", { name: "Action order" }).getByRole("listitem").first()).toContainText("Summarize");
  await openPage(page, "Inbox");
  const lunch = row(section(page, "Uncategorized"), "Lunch on Thursday?");
  expect((await rowButtonNames(lunch)).slice(3, 5)).toEqual(["Classify", "Summarize"]); // the forced action is still the first action
  await lunch.getByRole("button", { name: "Summarize", exact: true }).click();
  await expect(toasts(page)).toContainText("Summarize started");
  await expect(lunch.getByRole("button", { name: "Working: show run details" })).toBeVisible();
});

test("an action with a prefix shows only in sections whose label starts with it", async ({ page }) => {
  await createAction(page, { label: "File it", skill: "file-it", where: "Labels starting with some text", prefix: "fin" });
  await expect(toasts(page)).toContainText("Created File it");
  await expect(actionItem(page, "File it")).toContainText("Labels starting with “fin”");
  await openPage(page, "Settings");
  for (let i = 0; i < 6; i++) await page.getByRole("button", { name: "Move File it up" }).click();
  await openPage(page, "Inbox");
  expect(await rowButtonNames(row(section(page, "finance"), "Budget notes"))).toContain("File it");
  expect(await rowButtonNames(row(section(page, "news"), "Weekly roundup: ten links worth your time"))).not.toContain("File it");
  expect(await rowButtonNames(row(section(page, "Uncategorized"), "Lunch on Thursday?"))).not.toContain("File it");
});

test("an action for Uncategorized only shows nowhere else", async ({ page }) => {
  await createAction(page, { label: "Triage", skill: "triage-email", where: "Uncategorized only" });
  await expect(toasts(page)).toContainText("Created Triage");
  await openPage(page, "Settings");
  for (let i = 0; i < 6; i++) await page.getByRole("button", { name: "Move Triage up" }).click();
  await openPage(page, "Inbox");
  expect(await rowButtonNames(row(section(page, "Uncategorized"), "Lunch on Thursday?"))).toContain("Triage");
  expect(await rowButtonNames(row(section(page, "finance"), "Budget notes"))).not.toContain("Triage");
});

test("the form checks the label, the skill and the prefix before it sends anything", async ({ page }) => {
  await page.getByRole("button", { name: "New action" }).click();
  const dialog = page.getByRole("dialog", { name: "New action" });
  await dialog.getByRole("button", { name: "Create action" }).click();
  await expect(dialog.getByRole("alert").filter({ hasText: "Give the action a label." })).toBeVisible();
  await expect(dialog.getByLabel("Label", { exact: true })).toBeFocused();
  await dialog.getByLabel("Label", { exact: true }).fill("Thing");
  await dialog.getByRole("button", { name: "Create action" }).click();
  await expect(dialog.getByRole("alert")).toContainText("Pick a skill, or turn on Draft to finish this later.");
  await dialog.getByRole("combobox", { name: "Skill" }).fill("thing-skill");
  await dialog.getByRole("radio", { name: /^Labels starting with some text/ }).check();
  await dialog.getByRole("button", { name: "Create action" }).click();
  await expect(dialog.getByRole("alert")).toContainText("Type the text the label names start with.");
  await dialog.getByRole("button", { name: "Cancel" }).click();
  await expect(page.getByTestId("actions-list").getByRole("listitem")).toHaveCount(10); // nothing was created
});

test("the skill box suggests the known skills, and any name can be typed", async ({ page }) => {
  await page.getByRole("button", { name: "New action" }).click();
  const dialog = page.getByRole("dialog", { name: "New action" });
  const skill = dialog.getByRole("combobox", { name: "Skill" });
  await skill.click();
  const list = dialog.getByRole("listbox", { name: "Suggested skills" });
  await expect(list.getByRole("option", { name: /classify-emails/ })).toBeVisible();
  await skill.fill("job");
  await expect(list.getByRole("option")).toContainText([/list-job-postings-from-email/, /apply-to-jobs-in-email/].slice(0, 1));
  await list.getByRole("option", { name: /list-job-postings-from-email/ }).click();
  await expect(skill).toHaveValue("list-job-postings-from-email");
  await skill.fill("a-skill-that-is-not-listed");
  await expect(skill).toHaveValue("a-skill-that-is-not-listed");
});

test("the skill box works by keyboard: arrows to a suggestion, Enter to take it", async ({ page }) => {
  await page.getByRole("button", { name: "New action" }).click();
  const dialog = page.getByRole("dialog", { name: "New action" });
  const skill = dialog.getByRole("combobox", { name: "Skill" });
  await skill.fill("classify-all");
  await skill.press("ArrowDown");
  await skill.press("Enter");
  await expect(skill).toHaveValue("classify-all-emails");
});

test("Escape with the skill suggestions open closes only the suggestions", async ({ page }) => {
  await page.getByRole("button", { name: "New action" }).click();
  const dialog = page.getByRole("dialog", { name: "New action" });
  const skill = dialog.getByRole("combobox", { name: "Skill" });
  await skill.fill("classify");
  await expect(dialog.getByRole("listbox", { name: "Suggested skills" })).toBeVisible();
  await skill.press("Escape");
  await expect(dialog.getByRole("listbox", { name: "Suggested skills" })).toHaveCount(0);
  await expect(dialog).toBeVisible();
  await expect(skill).toHaveValue("classify");
  await skill.press("Escape"); // with the list closed, Escape closes the form as usual
  await expect(dialog).toHaveCount(0);
});

test("an icon is picked from the set", async ({ page }) => {
  await page.getByRole("button", { name: "New action" }).click();
  const dialog = page.getByRole("dialog", { name: "New action" });
  await dialog.getByRole("searchbox", { name: "Search icons" }).fill("star");
  const picks = dialog.getByRole("group", { name: "Icons" }).getByRole("button");
  await expect(picks.first()).toBeVisible();
  const label = await picks.first().getAttribute("aria-label");
  await picks.first().click();
  await expect(picks.first()).toHaveAttribute("aria-pressed", "true");
  await expect(dialog).toContainText(`Selected: ${label}`);
  await dialog.getByRole("searchbox", { name: "Search icons" }).fill("zzzzzz");
  await expect(dialog.getByRole("status")).toContainText("No icons match");
});

test("edit an action: the new label is saved and shown", async ({ page }) => {
  await createAction(page, { label: "Summarize", skill: "summarize-email" });
  await expect(toasts(page)).toContainText("Created Summarize");
  await page.getByRole("button", { name: "Edit Summarize" }).click();
  const dialog = page.getByRole("dialog", { name: "Edit Summarize" });
  await dialog.getByLabel("Label", { exact: true }).fill("Summarise");
  await dialog.getByRole("button", { name: "Save changes" }).click();
  await expect(toasts(page)).toContainText("Saved Summarise");
  await expect(actionItem(page, "Summarise")).toBeVisible();
  await expect(page.getByRole("button", { name: "Edit Summarize" })).toHaveCount(0);
});

test("a draft never shows on a row, and publishing brings it back", async ({ page }) => {
  await createAction(page, { label: "Summarize", skill: "summarize-email" });
  await expect(toasts(page)).toContainText("Created Summarize");
  await page.getByRole("button", { name: "Edit Summarize" }).click();
  const dialog = page.getByRole("dialog", { name: "Edit Summarize" });
  await dialog.getByRole("switch", { name: "Draft" }).click();
  await dialog.getByRole("button", { name: "Save changes" }).click();
  await expect(actionItem(page, "Summarize")).toContainText("Draft");

  const menuHas = async (name: string) => {
    await openPage(page, "Inbox");
    const lunch = row(section(page, "Uncategorized"), "Lunch on Thursday?");
    await lunch.getByRole("button", { name: "More actions" }).click();
    const found = await page.getByRole("menuitem", { name }).count();
    await page.keyboard.press("Escape");
    return found;
  };
  expect(await menuHas("Summarize")).toBe(0);

  await openPage(page, "Actions");
  await page.getByRole("button", { name: "Publish Summarize" }).click();
  await expect(toasts(page)).toContainText("Published Summarize");
  await expect(actionItem(page, "Summarize")).not.toContainText("Draft");
  expect(await menuHas("Summarize")).toBe(1);
});

test("a draft needs no skill, but cannot be published without one", async ({ page }) => {
  await createAction(page, { label: "Later", skill: "", draft: true });
  await expect(toasts(page)).toContainText("Created Later");
  const item = actionItem(page, "Later");
  await expect(item).toContainText("No skill yet");
  await expect(item.getByRole("button", { name: "Publish Later" })).toBeDisabled();
  await expect(item).toContainText("Pick a skill first");
  // the seeded draft without a skill is the same
  await expect(page.getByRole("button", { name: "Publish Propose WorkFlowy update" })).toBeDisabled();
  // give it a skill and it can be published
  await page.getByRole("button", { name: "Edit Later" }).click();
  const dialog = page.getByRole("dialog", { name: "Edit Later" });
  await dialog.getByRole("combobox", { name: "Skill" }).fill("do-later");
  await dialog.getByRole("button", { name: "Save changes" }).click();
  await expect(item.getByRole("button", { name: "Publish Later" })).toBeEnabled();
});

test("a seeded draft with a skill can be published", async ({ page }) => {
  await page.getByRole("button", { name: "Publish Update WorkFlowy" }).click();
  await expect(toasts(page)).toContainText("Published Update WorkFlowy");
  await expect(actionItem(page, "Update WorkFlowy")).not.toContainText("Draft");
  await openPage(page, "Inbox");
  const lunch = row(section(page, "Uncategorized"), "Lunch on Thursday?");
  await lunch.getByRole("button", { name: "More actions" }).click();
  await expect(page.getByRole("menuitem", { name: "Update WorkFlowy" })).toBeVisible();
});

test("delete asks first; Cancel keeps it, and Delete action removes it everywhere", async ({ page }) => {
  await createAction(page, { label: "Summarize", skill: "summarize-email" });
  await expect(toasts(page)).toContainText("Created Summarize");
  await page.getByRole("button", { name: "Delete Summarize" }).click();
  const ask = page.getByRole("alertdialog");
  await expect(ask).toContainText("Delete Summarize?");
  await expect(ask.getByRole("button", { name: "Cancel" })).toBeFocused();
  await ask.getByRole("button", { name: "Cancel" }).click();
  await expect(actionItem(page, "Summarize")).toBeVisible();

  await page.getByRole("button", { name: "Delete Summarize" }).click();
  await page.getByRole("alertdialog").getByRole("button", { name: "Delete action" }).click();
  await expect(toasts(page)).toContainText("Deleted Summarize");
  await expect(page.getByRole("button", { name: "Edit Summarize" })).toHaveCount(0);
  await expect(page.getByTestId("actions-list").getByRole("listitem")).toHaveCount(10);
  await openPage(page, "Settings");
  await expect(page.getByRole("list", { name: "Action order" })).not.toContainText("Summarize");
});

test("a seeded action that is deleted stays deleted", async ({ page }) => {
  await page.getByRole("button", { name: "Delete List job postings" }).click();
  await page.getByRole("alertdialog").getByRole("button", { name: "Delete action" }).click();
  await expect(toasts(page)).toContainText("Deleted List job postings");
  await page.reload();
  await expect(page.getByRole("button", { name: "Edit List job postings" })).toHaveCount(0);
  await openPage(page, "Inbox");
  expect(await rowButtonNames(section(page, "job-hunt").getByRole("listitem").first())).not.toContain("List job postings");
});

test("Refresh skills asks Claude for the list and adds it to the suggestions", async ({ page, hooks }) => {
  await hooks.freezeClock();
  await page.getByRole("button", { name: "New action" }).click();
  const dialog = page.getByRole("dialog", { name: "New action" });
  await dialog.getByRole("button", { name: "Refresh skills" }).click();
  await expect(dialog.getByRole("status")).toContainText("Refreshing skills");
  await expect.poll(async () => (await hooks.activeRuns(page.context().request)).length).toBe(1);
  const [run] = await hooks.activeRuns(page.context().request);
  await hooks.completeRun(run!.id);
  await expect(toasts(page)).toContainText("Skill list updated", { timeout: 20_000 });
  await dialog.getByRole("combobox", { name: "Skill" }).click();
  await expect(dialog.getByRole("option", { name: /classify-emails/ })).toContainText("From Claude");
});

test("the new action form opens, fills and saves by keyboard alone", async ({ page }) => {
  await page.getByRole("button", { name: "New action" }).focus();
  await page.keyboard.press("Enter");
  const dialog = page.getByRole("dialog", { name: "New action" });
  await expect(dialog).toBeVisible();
  await page.getByLabel("Label", { exact: true }).focus();
  await page.keyboard.type("By keys");
  await page.getByRole("combobox", { name: "Skill" }).focus();
  await page.keyboard.type("keyboard-skill");
  await dialog.getByRole("button", { name: "Create action" }).focus();
  await page.keyboard.press("Enter");
  await expect(toasts(page)).toContainText("Created By keys");
  await expect(dialog).toHaveCount(0);
});
