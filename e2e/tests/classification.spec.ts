import { expect, test } from "../helpers/app";
import { openPage, toasts } from "../helpers/ui";

type Page = import("@playwright/test").Page;

const save = (page: Page) => page.getByRole("button", { name: "Save rules" });
const discard = (page: Page) => page.getByRole("button", { name: "Discard changes" });
// A row's name is its label, then its summary.
const rowName = (name: string) => new RegExp(`^${name}(\\s|$)`);
const row = (page: Page, name: string) => page.getByRole("button", { name: rowName(name) });
const category = (page: Page, name: string) => page.getByRole("group", { name });
/** Opens a category's row if it is closed, and returns its fields. */
async function openCategory(page: Page, name: string) {
  if ((await row(page, name).getAttribute("aria-expanded")) !== "true") await row(page, name).click();
  return category(page, name);
}
const preview = (page: Page) => page.getByRole("region", { name: "Preview" });
const skill = (page: Page) => page.getByRole("region", { name: "Account skill" });

test.beforeEach(async ({ page }) => {
  await openPage(page, "Classification");
});

test("a fresh page shows version 1, nothing to save, and a preview with no categories", async ({ page }) => {
  await expect(page.getByRole("status").filter({ hasText: "Saved. Version 1." })).toBeVisible();
  await expect(save(page)).toBeDisabled();
  await expect(discard(page)).toBeDisabled();
  // nothing written yet, but every label Claude may choose is listed by name
  await expect(preview(page)).not.toContainText("(none defined)");
  for (const name of ["Family", "finance", "job-hunt", "news", "projects/alpha", "receipts", "travel"]) {
    await expect(preview(page)).toContainText(`- ${name}`);
  }
  await expect(preview(page)).toContainText("judge it by its name");
  await expect(preview(page)).not.toContainText("- ?news");
  await expect(preview(page)).not.toContainText("priority:");
  await expect(page.getByRole("switch", { name: /Archive when the latest message is only/ })).toBeChecked();
  await expect(page.getByRole("switch", { name: /Allow the classifier to suggest a label/ })).not.toBeChecked();
});

test("every base label has a category to describe; AI labels and tags do not", async ({ page }) => {
  const rows = page.getByRole("list", { name: "Categories" }).getByRole("button");
  await expect(rows).toHaveText([/Family/, /finance/, /job-hunt/, /news/, /old-projects/, /projects\/alpha/, /receipts/, /travel/]);
});

test("categories start closed; a press opens one, closes the others, and keeps what was typed", async ({ page }) => {
  await expect(row(page, "news")).toHaveAttribute("aria-expanded", "false");
  await expect(category(page, "news")).toHaveCount(0);
  await row(page, "news").press("Enter");
  await category(page, "news").getByRole("textbox", { name: "Description" }).fill("Kept while closed.");
  await row(page, "travel").click();
  await expect(row(page, "news")).toHaveAttribute("aria-expanded", "false");
  await expect(category(page, "news")).toBeHidden();
  await row(page, "travel").click();
  await expect(category(page, "travel")).toBeHidden();
  await expect((await openCategory(page, "news")).getByRole("textbox", { name: "Description" })).toHaveValue("Kept while closed.");
});

test("edit the rules and save: the version rises and the preview shows what will be sent", async ({ page }) => {
  await page.getByRole("textbox", { name: "General instructions" }).fill("Newsletters are never urgent.");
  await (await openCategory(page, "news")).getByRole("textbox", { name: "Description" }).fill("Digests and headlines I read later.");
  await category(page, "news").getByRole("textbox", { name: /^Keywords/ }).fill("digest, headlines , roundup");
  await category(page, "news").getByRole("textbox", { name: /^Examples/ }).fill("Weekly roundup\nMorning briefing");
  await expect(page.getByRole("status").filter({ hasText: "You have unsaved changes." })).toBeVisible();
  await expect(preview(page)).toContainText("Save your changes to update it."); // the preview is of the saved rules
  await expect(preview(page)).not.toContainText("Digests and headlines");

  await save(page).click();
  await expect(toasts(page)).toContainText("Rules saved as version 2");
  await expect(page.getByRole("status").filter({ hasText: "Saved. Version 2." })).toBeVisible();
  await expect(preview(page)).toContainText("Newsletters are never urgent.");
  await expect(preview(page)).toContainText("Digests and headlines I read later.");
  await expect(preview(page)).toContainText("digest");
  await expect(preview(page)).toContainText("roundup");
  await expect(preview(page)).toContainText("Morning briefing");
  await expect(preview(page)).not.toContainText("(none defined)");
  await expect(save(page)).toBeDisabled();

  // saved on the server, not just on the page
  await page.reload();
  await openCategory(page, "news");
  await expect(category(page, "news").getByRole("textbox", { name: "Description" })).toHaveValue("Digests and headlines I read later.");
  await expect(category(page, "news").getByRole("textbox", { name: /^Keywords/ })).toHaveValue("digest, headlines, roundup");
  await expect(page.getByRole("status").filter({ hasText: "Saved. Version 2." })).toBeVisible();
});

test("each save that changes something raises the version again", async ({ page }) => {
  await page.getByRole("textbox", { name: "General instructions" }).fill("First.");
  await save(page).click();
  await expect(page.getByRole("status").filter({ hasText: "Saved. Version 2." })).toBeVisible();
  await page.getByRole("textbox", { name: "General instructions" }).fill("Second.");
  await save(page).click();
  await expect(page.getByRole("status").filter({ hasText: "Saved. Version 3." })).toBeVisible();
  await expect(skill(page)).toContainText("Rules version 3.");
});

test("the two switches are saved with the rules", async ({ page }) => {
  await page.getByRole("switch", { name: /Archive when the latest message is only/ }).click();
  await page.getByRole("switch", { name: /Allow the classifier to suggest a label/ }).click();
  await save(page).click();
  await expect(toasts(page)).toContainText("Rules saved as version 2");
  await page.reload();
  await expect(page.getByRole("switch", { name: /Archive when the latest message is only/ })).not.toBeChecked();
  await expect(page.getByRole("switch", { name: /Allow the classifier to suggest a label/ })).toBeChecked();
});

test("Discard changes puts back what was saved", async ({ page }) => {
  const general = page.getByRole("textbox", { name: "General instructions" });
  await general.fill("Something I will not keep.");
  await discard(page).click();
  await expect(general).toHaveValue("");
  await expect(save(page)).toBeDisabled();
});

test("leaving with unsaved changes asks first; staying keeps them", async ({ page }) => {
  await page.getByRole("textbox", { name: "General instructions" }).fill("Unsaved thoughts.");
  await page.getByRole("link", { name: "Settings" }).click();
  const ask = page.getByRole("alertdialog", { name: "Leave without saving?" });
  await expect(ask).toBeVisible();
  await ask.getByRole("button", { name: "Cancel" }).click();
  await expect(page).toHaveURL(/\/classification$/);
  await expect(page.getByRole("textbox", { name: "General instructions" })).toHaveValue("Unsaved thoughts.");
  await page.getByRole("link", { name: "Settings" }).click();
  await page.getByRole("alertdialog").getByRole("button", { name: "Leave without saving" }).click();
  await expect(page).toHaveURL(/\/settings$/);
});

test("the account skill starts out of date, and Mark as synced asks first, then shows it in sync", async ({ page }) => {
  await expect(skill(page)).toContainText("The account skill has never been marked as matching.");
  await expect(skill(page)).toContainText("Out of date");
  await skill(page).getByRole("button", { name: "Mark as synced" }).click();
  const ask = page.getByRole("alertdialog", { name: "Mark the account skill as synced?" });
  await expect(ask).toContainText("rules version 1");
  await ask.getByRole("button", { name: "Cancel" }).click();
  await expect(skill(page)).toContainText("Out of date");
  await skill(page).getByRole("button", { name: "Mark as synced" }).click();
  await page.getByRole("alertdialog").getByRole("button", { name: "Mark as synced" }).click();
  await expect(toasts(page)).toContainText("Marked as synced");
  await expect(skill(page)).toContainText("The account skill matches version 1.");
  await expect(skill(page)).toContainText("In sync");
  await expect(skill(page)).toContainText("The account skill is already marked as matching these rules.");
});

test("a new version of the rules makes the account skill out of date again", async ({ page }) => {
  await skill(page).getByRole("button", { name: "Mark as synced" }).click();
  await page.getByRole("alertdialog").getByRole("button", { name: "Mark as synced" }).click();
  await expect(skill(page)).toContainText("In sync");
  await page.getByRole("textbox", { name: "General instructions" }).fill("A change.");
  await save(page).click();
  await expect(skill(page)).toContainText("Out of date");
  await expect(skill(page)).toContainText("The account skill matches version 1.");
  await expect(skill(page)).toContainText("Rules version 2.");
});

test("Send to Claude waits for saved changes, then starts a run that finishes", async ({ page, hooks }) => {
  await hooks.freezeClock();
  await page.getByRole("textbox", { name: "General instructions" }).fill("Draft change.");
  await expect(skill(page).getByRole("button", { name: "Send to Claude" })).toHaveAttribute("aria-disabled", "true");
  await expect(skill(page)).toContainText("Save your changes first. Only saved rules are sent.");
  await save(page).click();
  await expect(toasts(page)).toContainText("Rules saved as version 2");
  await skill(page).getByRole("button", { name: "Send to Claude" }).click();
  await expect(skill(page).getByRole("status").filter({ hasText: "Sending the rules to Claude" })).toBeVisible();
  await expect.poll(async () => (await hooks.activeRuns(page.context().request)).length).toBe(1);
  const [run] = await hooks.activeRuns(page.context().request);
  expect(run!.kind).toBe("propose_skill_update");
  await hooks.completeRun(run!.id);
  await expect(skill(page).getByRole("status").filter({ hasText: "Done" })).toBeVisible({ timeout: 20_000 });
});

test("too much text is refused before saving", async ({ page }) => {
  await (await openCategory(page, "news")).getByRole("textbox", { name: /^Keywords/ }).fill(Array.from({ length: 51 }, (_, i) => `k${i}`).join(", "));
  await save(page).click();
  await expect(page.getByRole("alert")).toContainText("news: use 50 keywords or fewer.");
  await expect(page.getByRole("status").filter({ hasText: "You have unsaved changes." })).toBeVisible();
});

test("the empty page explains itself, lists labels with no description and jumps to each one's box", async ({ page }) => {
  const help = page.getByRole("region", { name: "Labels without a description" });
  await expect(help).toContainText("Claude can only choose from your own labels");
  await expect(help.getByRole("listitem")).toHaveCount(8);
  await help.getByRole("button", { name: "Add details for news" }).click();
  await expect(category(page, "news").getByRole("textbox", { name: "Description" })).toBeFocused();
  // once described, the label leaves the list
  await category(page, "news").getByRole("textbox", { name: "Description" }).fill("Digests I read later.");
  await expect(help.getByRole("listitem")).toHaveCount(7);
});

test("a label can be made on this page; it is then offered to Claude", async ({ page }) => {
  await page.getByRole("textbox", { name: "New label name" }).fill("taxes");
  await page.getByRole("button", { name: "Create label" }).click();
  await expect(toasts(page)).toContainText("Created label taxes");
  await expect(row(page, "taxes")).toBeVisible();
  await expect(preview(page)).toContainText("- taxes");
  // a name that is already taken is refused before the server is asked
  await page.getByRole("textbox", { name: "New label name" }).fill("News");
  await page.getByRole("button", { name: "Create label" }).click();
  await expect(page.getByRole("alert").filter({ hasText: "already exists" })).toBeVisible();
});

test("a label turned into a non-group leaves the categories, but its rules are kept in the hidden list and stay editable", async ({ page }) => {
  await (await openCategory(page, "finance")).getByRole("textbox", { name: "Description" }).fill("Bills and statements.");
  await save(page).click();
  await expect(toasts(page)).toContainText("Rules saved as version 2");

  // make finance a tag, not a group (Settings, Names)
  await openPage(page, "Settings");
  const names = page.getByRole("region", { name: "Labels that are not groups" });
  await names.getByRole("button", { name: "Choose labels" }).click();
  await page.getByRole("menuitemcheckbox", { name: "finance", exact: true }).click();
  await page.keyboard.press("Escape");
  await expect(names.getByRole("button", { name: /^Show all/ })).toBeVisible();

  await openPage(page, "Classification");
  await expect(page.getByRole("list", { name: "Categories" }).getByRole("button", { name: rowName("finance") })).toHaveCount(0);
  const hidden = page.getByRole("region", { name: "Hidden groups" });
  await expect(hidden).toContainText("not active for classification");
  await hidden.getByRole("button", { name: "Click to see the full list" }).click();
  await hidden.getByRole("button", { name: rowName("finance") }).click();
  const box = hidden.getByRole("group", { name: "finance" }).getByRole("textbox", { name: "Description" });
  await expect(box).toHaveValue("Bills and statements.");
  await box.fill("Bills, statements and tax papers.");
  await save(page).click();
  await expect(toasts(page)).toContainText("Rules saved as version 3");
});
