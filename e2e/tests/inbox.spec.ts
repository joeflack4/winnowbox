import { expect, test } from "../helpers/app";
import { buttonNames, checkbox, openInbox, row, section, sectionTitles, subjects } from "../helpers/ui";

test.beforeEach(async ({ page }) => {
  await openInbox(page);
});

test("the made-up mail is marked as such on every page", async ({ page }) => {
  const banner = page.getByRole("status").filter({ hasText: "Sample mailbox:" });
  await expect(banner).toContainText("made-up emails");
  await expect(banner).toContainText("Nothing here touches a real mailbox");
  for (const path of ["/actions", "/settings", "/classification"]) {
    await page.goto(path);
    await expect(page.getByRole("status").filter({ hasText: "Sample mailbox:" })).toBeVisible();
  }
});

test("sections come in the owner's order, Uncategorized first, each base label before its AI label", async ({ page }) => {
  expect(await sectionTitles(page)).toEqual([
    "Uncategorized",
    "Family", // a capital letter does not push it to the end: names are ordered ignoring case
    "finance",
    "job-hunt",
    "?job-hunt",
    "news",
    "?news",
    "?newsletters", // an AI label with no base label takes the place its base would have
    "projects/alpha",
    "receipts",
    "?travel", // its base label exists but has no inbox email, so only the AI section shows
  ]);
  await expect(page.getByRole("heading", { level: 2 }).first()).toContainText("Uncategorized");
});

test("a section is shown only when an inbox email has its label, and only inbox emails are shown", async ({ page }) => {
  const headings = await sectionTitles(page);
  expect(headings).not.toContain("old-projects"); // exists, but its only email is archived
  expect(headings).not.toContain("travel");
  await expect(page.getByRole("button", { name: "Archived: old thread" })).toHaveCount(0);
  await expect(page.getByRole("button", { name: "In the trash" })).toHaveCount(0);
  await expect(page.getByRole("button", { name: "Last year's trip" })).toHaveCount(0);
  await expect(page.getByText("27 emails in your inbox")).toBeVisible();
});

test("AI sections say they are unconfirmed, base sections do not", async ({ page }) => {
  await expect(section(page, "?news")).toContainText("AI, unconfirmed");
  await expect(section(page, "news")).not.toContainText("AI, unconfirmed");
  await expect(page.getByRole("heading", { level: 2, name: /^\?news AI, unconfirmed 3 emails$/ })).toBeVisible();
});

test("Uncategorized lists the emails with no group label, including one with only a priority label", async ({ page }) => {
  const uncategorized = section(page, "Uncategorized");
  expect(await subjects(uncategorized)).toEqual([
    "Lunch on Thursday?",
    "Contract needs your signature", // only has priority:high, which is a tag and never a group
    "Draft agenda",
    "Parking permit",
    "Quarterly report",
    "Confirming the venue",
    "Room booking",
    "Ignore this: a message that talks to the assistant",
    "Schedule change",
  ]);
  await expect(row(uncategorized, "Contract needs your signature")).toContainText("high");
});

test("an email that has two labels shows once in each of its sections", async ({ page }) => {
  const subject = "Invoice 77 and its receipt";
  await expect(row(section(page, "finance"), subject)).toBeVisible();
  await expect(row(section(page, "receipts"), subject)).toBeVisible();
  await expect(row(page, subject)).toHaveCount(2);
  // the same for an email with both a base and an AI label
  await expect(row(section(page, "news"), "Policy update from the council")).toBeVisible();
  await expect(row(section(page, "?news"), "Policy update from the council")).toBeVisible();
});

test("checking one copy of an email checks the other, and it counts once", async ({ page }) => {
  const subject = "Invoice 77 and its receipt";
  const first = row(section(page, "finance"), subject);
  const second = row(section(page, "receipts"), subject);
  await checkbox(first).check();
  await expect(checkbox(second)).toBeChecked();
  await expect(page.getByRole("region", { name: "Bulk actions" })).toContainText("1 selected");
  await checkbox(second).uncheck();
  await expect(checkbox(first)).not.toBeChecked();
  await expect(page.getByRole("region", { name: "Bulk actions" })).toHaveCount(0);
});

test("a section collapses and expands from its header, and stays collapsed after a reload", async ({ page }) => {
  const header = page.getByRole("button", { name: /^finance 5 emails$/ });
  const rows = section(page, "finance").getByRole("checkbox", { name: /^Select / });
  await expect(header).toHaveAttribute("aria-expanded", "true");
  await expect(rows).toHaveCount(5);

  await header.click();
  await expect(header).toHaveAttribute("aria-expanded", "false");
  await expect(rows).toHaveCount(0);
  await expect(header).toContainText("5"); // the count stays on the header

  await openInbox(page); // a new page load
  await expect(page.getByRole("button", { name: /^finance 5 emails$/ })).toHaveAttribute("aria-expanded", "false");
  await expect(section(page, "finance").getByRole("checkbox", { name: /^Select / })).toHaveCount(0);

  await page.getByRole("button", { name: /^finance 5 emails$/ }).click();
  await expect(section(page, "finance").getByRole("checkbox", { name: /^Select / })).toHaveCount(5);
});

test("collapsing one section leaves the others alone", async ({ page }) => {
  await page.getByRole("button", { name: /^news 2 emails$/ }).click();
  await expect(section(page, "news").getByRole("checkbox", { name: /^Select / })).toHaveCount(0);
  await expect(section(page, "?news").getByRole("checkbox", { name: /^Select / })).toHaveCount(3);
  await expect(section(page, "Uncategorized").getByRole("checkbox", { name: /^Select / })).toHaveCount(9);
});

test("an email with no subject is shown as (no subject)", async ({ page }) => {
  await expect(row(section(page, "finance"), "(no subject)")).toBeVisible();
});

test("a subject with non-ASCII characters is shown whole", async ({ page }) => {
  await expect(row(section(page, "Family"), "Réservation confirmée ✈")).toBeVisible();
});

test("every row has a checkbox first, then the subject, then its buttons", async ({ page }) => {
  const r = row(section(page, "news"), "Weekly roundup: ten links worth your time");
  const order = await r.evaluate((li) => {
    const box = li.querySelector("input[type=checkbox]")!;
    const title = [...li.querySelectorAll("button")].find((b) => b.textContent?.startsWith("Weekly roundup"))!;
    const group = li.querySelector("[role=group]")!;
    const before = (a: Element, b: Element) => Boolean(a.compareDocumentPosition(b) & Node.DOCUMENT_POSITION_FOLLOWING);
    return [before(box, title), before(title, group)];
  });
  expect(order).toEqual([true, true]);
  expect(await buttonNames(r)).toHaveLength(2); // the actions; Move, Label, Archive and the ellipsis make up the rest
});

test("an empty Uncategorized section says there is nothing to sort", async ({ page }) => {
  const uncategorized = section(page, "Uncategorized");
  const all = uncategorized.getByRole("checkbox", { name: /^Select / });
  const count = await all.count();
  for (let i = 0; i < count; i++) await all.nth(i).check();
  await expect(page.getByRole("region", { name: "Bulk actions" })).toContainText(`${count} selected`);
  await page.getByRole("region", { name: "Bulk actions" }).getByRole("button", { name: "Archive" }).click();
  await expect(uncategorized).toContainText("Nothing to sort");
  // it stays the first section even when empty
  expect((await sectionTitles(page))[0]).toBe("Uncategorized");
});
