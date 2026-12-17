import { expect, test } from "../helpers/app";
import { checkbox, labelIds, openInbox, openPage, row, section, sectionTitles, toasts } from "../helpers/ui";

const LUNCH = "Lunch on Thursday?";
const ROUNDUP = "Weekly roundup: ten links worth your time"; // only the label "news"

const bar = (page: import("@playwright/test").Page) => page.getByRole("region", { name: "Bulk actions" });

test.describe("in the inbox", () => {
  test.beforeEach(async ({ page }) => {
    await openInbox(page);
  });

  test("create a label and add it: the email leaves Uncategorized for the new section", async ({ page }) => {
    await checkbox(row(section(page, "Uncategorized"), LUNCH)).check();
    await bar(page).getByRole("button", { name: "Add label" }).click();
    await page.getByRole("menuitem", { name: /Create new label/ }).click();
    const dialog = page.getByRole("dialog", { name: "Create new label" });
    await dialog.getByLabel("Label name").fill("lunches");
    await dialog.getByRole("button", { name: "Create and add" }).click();
    await expect(toasts(page)).toContainText("Added lunches to 1 email");
    await expect(row(section(page, "lunches"), LUNCH)).toBeVisible();
    await expect(row(section(page, "Uncategorized"), LUNCH)).toHaveCount(0);
    expect(await sectionTitles(page)).toContain("lunches");
    expect(Object.keys(await labelIds(page))).toContain("lunches"); // it exists in Gmail now
  });

  test("a new label name is checked before anything is sent", async ({ page }) => {
    await checkbox(row(section(page, "Uncategorized"), LUNCH)).check();
    await bar(page).getByRole("button", { name: "Add label" }).click();
    await page.getByRole("menuitem", { name: /Create new label/ }).click();
    const dialog = page.getByRole("dialog", { name: "Create new label" });
    const create = dialog.getByRole("button", { name: "Create and add" });
    await dialog.getByLabel("Label name").fill("?mine");
    await create.click();
    await expect(dialog.getByRole("alert")).toContainText("can't start with ?");
    await dialog.getByLabel("Label name").fill("NEWS"); // the same as news, ignoring case
    await create.click();
    await expect(dialog.getByRole("alert")).toContainText("already exists");
    await dialog.getByLabel("Label name").fill("   ");
    await create.click();
    await expect(dialog.getByRole("alert")).toContainText("Enter a name.");
    await dialog.getByRole("button", { name: "Cancel" }).click();
    await expect(row(section(page, "Uncategorized"), LUNCH)).toBeVisible(); // nothing changed
    expect(Object.keys(await labelIds(page))).not.toContain("?mine");
  });

  test("add an existing label to an email that already has one: it shows in both sections", async ({ page }) => {
    await checkbox(row(section(page, "news"), ROUNDUP)).check();
    await bar(page).getByRole("button", { name: "Add label" }).click();
    await page.getByRole("menuitem", { name: "finance" }).click();
    await expect(toasts(page)).toContainText("Added finance to 1 email");
    await expect(row(section(page, "finance"), ROUNDUP)).toBeVisible();
    await expect(row(section(page, "news"), ROUNDUP)).toBeVisible();
  });

  test("remove the last label: the email goes back to Uncategorized", async ({ page }) => {
    await expect(row(section(page, "Uncategorized"), ROUNDUP)).toHaveCount(0);
    await checkbox(row(section(page, "news"), ROUNDUP)).check();
    await bar(page).getByRole("button", { name: "Remove label" }).click();
    await page.getByRole("menuitem", { name: "news" }).click();
    await expect(toasts(page)).toContainText("Removed news from 1 email");
    await expect(row(section(page, "news"), ROUNDUP)).toHaveCount(0);
    await expect(row(section(page, "Uncategorized"), ROUNDUP)).toBeVisible();
    // the news section still has its other email
    await expect(section(page, "news").getByRole("checkbox")).toHaveCount(1);
  });

  test("removing one of two labels keeps the email in the other section", async ({ page }) => {
    const subject = "Invoice 77 and its receipt";
    await checkbox(row(section(page, "finance"), subject)).check();
    await bar(page).getByRole("button", { name: "Remove label" }).click();
    await page.getByRole("menuitem", { name: "finance" }).click();
    await expect(row(section(page, "finance"), subject)).toHaveCount(0);
    await expect(row(section(page, "receipts"), subject)).toBeVisible();
    await expect(row(section(page, "Uncategorized"), subject)).toHaveCount(0);
  });

  test("a priority label is a tag: adding it does not move the email out of Uncategorized", async ({ page }) => {
    await checkbox(row(section(page, "Uncategorized"), LUNCH)).check();
    await bar(page).getByRole("button", { name: "Add label" }).click();
    await page.getByRole("menuitem", { name: "priority:mid", exact: true }).click();
    await expect(row(section(page, "Uncategorized"), LUNCH)).toContainText("mid");
    expect(await sectionTitles(page)).not.toContain("priority:mid");
  });

  test("the Add label menu never offers an AI label", async ({ page }) => {
    await checkbox(row(section(page, "Uncategorized"), LUNCH)).check();
    await bar(page).getByRole("button", { name: "Add label" }).click();
    await expect(page.getByRole("menuitem", { name: "news", exact: true })).toBeVisible();
    await expect(page.getByRole("menuitem", { name: "?news" })).toHaveCount(0);
  });
});

test.describe("in Settings", () => {
  test.beforeEach(async ({ page }) => {
    await openPage(page, "Settings");
  });

  const labels = (page: import("@playwright/test").Page) => page.getByRole("region", { name: "Labels" });

  test("create, rename and delete a label, with a question before the delete", async ({ page }) => {
    const region = labels(page);
    await region.getByRole("textbox", { name: "New label name" }).fill("garden");
    await region.getByRole("button", { name: "Create label" }).click();
    await expect(toasts(page)).toContainText("Created label garden");
    await expect(region.getByRole("list", { name: "Labels" })).toContainText("garden");

    await region.getByRole("button", { name: "Rename garden" }).click();
    const dialog = page.getByRole("dialog", { name: "Rename garden" });
    await dialog.getByRole("textbox").fill("allotment");
    await dialog.getByRole("button", { name: /^(Rename|Save)/ }).click();
    await expect(toasts(page)).toContainText("Renamed to allotment");
    await expect(region.getByRole("list", { name: "Labels" })).toContainText("allotment");
    await expect(region.getByRole("list", { name: "Labels" })).not.toContainText("garden");

    await region.getByRole("button", { name: "Delete allotment" }).click();
    const ask = page.getByRole("alertdialog");
    await expect(ask).toContainText("Gmail removes this label from every email that has it");
    await ask.getByRole("button", { name: "Cancel" }).click();
    await expect(region.getByRole("list", { name: "Labels" })).toContainText("allotment");
    await region.getByRole("button", { name: "Delete allotment" }).click();
    await page.getByRole("alertdialog").getByRole("button", { name: "Delete label" }).click();
    await expect(toasts(page)).toContainText("Deleted label allotment");
    await expect(region.getByRole("list", { name: "Labels" })).not.toContainText("allotment");
  });

  test("a label name that starts with ? or repeats one is refused", async ({ page }) => {
    const region = labels(page);
    await region.getByRole("textbox", { name: "New label name" }).fill("?secret");
    await region.getByRole("button", { name: "Create label" }).click();
    await expect(region.getByRole("alert")).toBeVisible();
    await region.getByRole("textbox", { name: "New label name" }).fill("FINANCE");
    await region.getByRole("button", { name: "Create label" }).click();
    await expect(region.getByRole("alert")).toContainText(/already/i);
  });

  test("deleting a label removes its section from the inbox", async ({ page }) => {
    const region = labels(page);
    await region.getByRole("button", { name: "Delete receipts" }).click();
    await page.getByRole("alertdialog").getByRole("button", { name: "Delete label" }).click();
    await expect(toasts(page)).toContainText("Deleted label receipts");
    await openPage(page, "Inbox");
    expect(await sectionTitles(page)).not.toContain("receipts");
    // "Invoice 77" had two labels: it is still in finance
    await expect(row(section(page, "finance"), "Invoice 77 and its receipt")).toBeVisible();
    // "Card statement ready" only had receipts: it keeps its priority tag and lands in Uncategorized
    await expect(row(section(page, "Uncategorized"), "Card statement ready")).toBeVisible();
  });
});
