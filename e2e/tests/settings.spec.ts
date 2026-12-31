import { EMAIL, PASSWORD, expect, httpError, test } from "../helpers/app";
import { openPage, row, saved, section, sectionTitles } from "../helpers/ui";

type Page = import("@playwright/test").Page;

const order = (page: Page) => page.getByRole("list", { name: "Section order" });
const prefixes = (page: Page) => page.getByRole("region", { name: "Labels that are not groups" });

test.beforeEach(async ({ page }) => {
  await openPage(page, "Settings");
});

test("the section order lists base labels only, with Uncategorized always first", async ({ page }) => {
  const items = order(page).getByRole("listitem");
  await expect(items.first()).toContainText("Uncategorized");
  await expect(items.first()).toContainText("Always first");
  await expect(items.first().getByRole("button")).toHaveCount(0);
  await expect(order(page)).not.toContainText("?news"); // an AI section always follows its base
  await expect(order(page)).toContainText("old-projects"); // a label with no inbox email is still orderable
});

test("moving a label up in Settings moves its sections in the inbox, AI section with it", async ({ page }) => {
  await page.getByRole("button", { name: "Move news up" }).click();
  await page.getByRole("button", { name: "Move news up" }).click();
  await page.getByRole("button", { name: "Move news up" }).click();
  await expect(order(page).getByRole("listitem").nth(1)).toContainText("news");
  await openPage(page, "Inbox");
  expect((await sectionTitles(page)).slice(0, 5)).toEqual(["Uncategorized", "news", "?news", "Family", "finance"]);
});

test("the order stays after a reload", async ({ page }) => {
  await page.getByRole("button", { name: "Move receipts up" }).click();
  await expect(page.getByRole("button", { name: "Move receipts down" })).toBeEnabled();
  await saved(page);
  await page.reload();
  await expect(order(page).getByRole("listitem").filter({ hasText: "receipts" })).toBeVisible();
  await openPage(page, "Inbox");
  const titles = await sectionTitles(page);
  expect(titles.indexOf("receipts")).toBeLessThan(titles.indexOf("projects/alpha"));
});

test("a label that is a name on the non-group list is a tag, not a section", async ({ page }) => {
  // names are picked from the labels that exist: there is no free-text box
  await expect(prefixes(page).getByRole("textbox", { name: "New name" })).toHaveCount(0);
  await prefixes(page).getByRole("button", { name: "Choose labels" }).click();
  await page.getByRole("menuitemcheckbox", { name: "finance", exact: true }).click();
  await page.keyboard.press("Escape");
  // only the first five chosen names show, until Show all
  await expect(prefixes(page).getByRole("list", { name: "Names" }).getByRole("listitem")).toHaveCount(5);
  await prefixes(page).getByRole("button", { name: /^Show all/ }).click();
  await expect(prefixes(page).getByRole("list", { name: "Names" })).toContainText("finance");
  await openPage(page, "Inbox");
  expect(await sectionTitles(page)).not.toContain("finance");
  // "Budget notes" had only finance: it is Uncategorized now, and shows the label as a chip
  const budget = row(section(page, "Uncategorized"), "Budget notes");
  await expect(budget).toBeVisible();
  await expect(budget).toContainText("finance");
  // "Invoice 77" keeps its other group
  await expect(row(section(page, "receipts"), "Invoice 77 and its receipt")).toBeVisible();
  // taking the name off the list brings the section back
  await openPage(page, "Settings");
  await prefixes(page).getByRole("button", { name: /^Show all/ }).click();
  await prefixes(page).getByRole("button", { name: "Remove finance" }).click();
  await expect(prefixes(page).getByRole("list", { name: "Names" })).not.toContainText("finance");
  await openPage(page, "Inbox");
  expect(await sectionTitles(page)).toContain("finance");
});

test("a prefix hides every label that starts with it, ignoring case", async ({ page }) => {
  await prefixes(page).getByRole("textbox", { name: "New prefix" }).fill("RE");
  await prefixes(page).getByRole("button", { name: "Add prefix" }).click();
  await expect(prefixes(page).getByRole("list", { name: "Prefixes" })).toContainText("RE");
  await openPage(page, "Inbox");
  expect(await sectionTitles(page)).not.toContain("receipts");
  await expect(row(section(page, "Uncategorized"), "Receipt for order 5521")).toBeVisible();
});

test("take priority: off both lists and the priority labels become sections", async ({ page }) => {
  await prefixes(page).getByRole("button", { name: "Remove priority:", exact: true }).click();
  await expect(prefixes(page).getByRole("list", { name: "Prefixes" })).toHaveCount(0);
  await prefixes(page).getByRole("button", { name: "Remove priority:high", exact: true }).click();
  await expect(prefixes(page).getByRole("list", { name: "Names" })).not.toContainText("priority:high");
  await openPage(page, "Inbox");
  expect(await sectionTitles(page)).toContain("priority:high");
  await expect(row(section(page, "priority:high"), "Contract needs your signature")).toBeVisible();
  await expect(row(section(page, "Uncategorized"), "Contract needs your signature")).toHaveCount(0);
});

test("a repeated or empty entry is refused with a message", async ({ page }) => {
  await prefixes(page).getByRole("button", { name: "Add prefix" }).click();
  await expect(prefixes(page).getByRole("alert")).toContainText("Type a prefix first.");
  await prefixes(page).getByRole("textbox", { name: "New prefix" }).fill("PRIORITY:");
  await prefixes(page).getByRole("button", { name: "Add prefix" }).click();
  await expect(prefixes(page).getByRole("alert")).toContainText("already in the list");
});

test("Connections says which mode the app is in, and the pipeline steps are in order and read only", async ({ page }) => {
  const connections = page.getByRole("region", { name: "Connections" });
  await expect(connections).toContainText("Demo (made-up mail)");
  await expect(connections).toContainText("Demo (pretend Claude)");
  await expect(connections).toContainText("Gmail: demo. Claude: demo.");
  await expect(connections.getByRole("term").filter({ hasText: "Last sync" })).toBeVisible();

  const steps = page.getByRole("list", { name: "Pipeline steps" }).getByRole("listitem");
  await expect(steps).toHaveCount(6);
  await expect(steps.nth(0)).toContainText("Tailored resume, cover letter and fit analysis");
  await expect(steps.nth(5)).toContainText("Videos");
  const sync = page.getByRole("button", { name: "Sync from skill" });
  await expect(sync).toBeDisabled();
  await expect(page.getByRole("region", { name: "Pipeline steps" })).toContainText("Later");
});

test("settings are the owner's, saved on the server: they are there after signing out and in again", async ({ page, allowConsole }) => {
  allowConsole(httpError(401, "/api/session")); // the sign-in page asks who is signed in, and is told nobody
  await page.getByRole("button", { name: "Move Family down" }).click();
  await expect(page.getByRole("button", { name: "Move Family up" })).toBeEnabled();
  await page.getByRole("button", { name: "Sign out" }).click();
  await expect(page).toHaveURL(/\/login$/);
  await page.getByLabel("Email").fill(EMAIL);
  await page.getByLabel("Password").fill(PASSWORD);
  await page.getByRole("button", { name: "Sign in" }).click();
  await expect(page.getByRole("heading", { level: 2, name: /^Uncategorized/ })).toBeVisible();
  expect((await sectionTitles(page)).slice(0, 3)).toEqual(["Uncategorized", "finance", "Family"]);
});
