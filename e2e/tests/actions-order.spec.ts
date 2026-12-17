import { expect, test } from "../helpers/app";
import { rowButtonNames, openInbox, openPage, row, section } from "../helpers/ui";

const first = (page: import("@playwright/test").Page, label: string) => section(page, label).getByRole("listitem").first();
const FIXED = ["Move to group", "Label", "Archive"];

test("a row shows five buttons in all (Move, Label, Archive, two actions), then the ellipsis whose menu lists every action with its icon", async ({ page }) => {
  await openInbox(page);
  const lunch = row(section(page, "Uncategorized"), "Lunch on Thursday?");
  expect(await rowButtonNames(lunch)).toEqual([...FIXED, "Classify", "Organize hierarchy", "More actions"]);

  await lunch.getByRole("button", { name: "More actions" }).click();
  const items = page.getByRole("menuitem");
  // every action, including the two already shown, then Delete
  await expect(items).toHaveText([/Classify/, /Organize hierarchy/, /Reply/, /Forward/, /Delete/]);
  for (const item of await items.all()) await expect(item.locator("svg")).toHaveCount(1); // an icon with each label
});

test("the ellipsis is always there, even when every action is already a button", async ({ page }) => {
  await openInbox(page);
  const roundup = row(section(page, "news"), "Weekly roundup: ten links worth your time");
  expect(await rowButtonNames(roundup)).toEqual([...FIXED, "Organize hierarchy", "Reply", "More actions"]);
});

test("a forced action is the first action in its section", async ({ page }) => {
  await openInbox(page);
  expect(await rowButtonNames(first(page, "?news"))).toEqual([...FIXED, "Confirm classification", "Organize hierarchy", "More actions"]);
  // ?job-hunt: Confirm first and no Apply to jobs until the label is confirmed; List job postings shows in both
  expect(await rowButtonNames(first(page, "?job-hunt"))).toEqual([...FIXED, "Confirm classification", "List job postings", "More actions"]);
  expect(await rowButtonNames(first(page, "job-hunt"))).toEqual([...FIXED, "Apply to jobs", "List job postings", "More actions"]);
});

test("an action in the ellipsis menu works like its button", async ({ page }) => {
  await openInbox(page);
  const lunch = row(section(page, "Uncategorized"), "Lunch on Thursday?");
  await lunch.getByRole("button", { name: "More actions" }).click();
  await page.getByRole("menuitem", { name: "Forward" }).click();
  const panel = lunch.getByRole("region", { name: "Thread: Lunch on Thursday?" });
  await expect(panel.getByRole("region", { name: "Forward", exact: true })).toBeVisible();
});

test("the ellipsis menu opens and works by keyboard alone", async ({ page }) => {
  await openInbox(page);
  const lunch = row(section(page, "Uncategorized"), "Lunch on Thursday?");
  await lunch.getByRole("button", { name: "More actions" }).focus();
  await page.keyboard.press("Enter");
  await expect(page.getByRole("menu")).toBeVisible();
  // the cursor moves into the menu before the arrow keys mean anything
  await expect.poll(() => page.evaluate(() => Boolean(document.activeElement?.closest("[role=menu]")))).toBe(true);
  await page.keyboard.press("End");
  await expect(page.getByRole("menuitem", { name: "Delete" })).toBeFocused(); // Delete is last
  await page.keyboard.press("ArrowUp");
  await expect(page.getByRole("menuitem", { name: "Forward" })).toBeFocused();
  await page.keyboard.press("Enter");
  await expect(lunch.getByRole("region", { name: "Thread: Lunch on Thursday?" }).getByRole("region", { name: "Forward", exact: true })).toBeVisible();
});

test("Settings marks the first two actions as buttons (5 buttons minus Move, Label and Archive) and the rest as menu only", async ({ page }) => {
  await openPage(page, "Settings");
  const order = page.getByRole("list", { name: "Action order" });
  const shown = order.getByRole("listitem").filter({ hasText: "Shown as buttons" });
  await expect(shown).toHaveCount(2);
  await expect(order.getByRole("listitem").filter({ hasText: "Forward" })).not.toContainText("Shown as buttons");
  await expect(order).not.toContainText("Archive"); // Archive, Delete and Move to group are always shown, so they are not ordered
  await expect(order).not.toContainText("Delete");
  await expect(page.getByText(/Move to group, Label, Archive and Delete are always shown/)).toBeVisible();
  // the forced ones are in their own group, and cannot be moved
  const always = page.getByRole("list", { name: "Always first" });
  await expect(always.getByRole("listitem")).toHaveText([/Confirm classification/, /Classify/, /Apply to jobs/, /Classify all/]);
  await expect(always.getByRole("button")).toHaveCount(0);
});

test("moving an action up in Settings changes the buttons on every row", async ({ page }) => {
  await openPage(page, "Settings");
  await page.getByRole("button", { name: "Move Reply up" }).click();
  await page.getByRole("button", { name: "Move Reply up" }).click();
  const order = page.getByRole("list", { name: "Action order" });
  await expect(order.getByRole("listitem").first()).toContainText("Reply");
  await expect(order.getByRole("listitem").first()).toContainText("Shown as buttons");
  await expect(order.getByRole("listitem").nth(2)).toContainText("Organize hierarchy");
  await expect(order.getByRole("listitem").nth(2)).not.toContainText("Shown as buttons");

  await openPage(page, "Inbox");
  const lunch = row(section(page, "Uncategorized"), "Lunch on Thursday?");
  expect(await rowButtonNames(lunch)).toEqual([...FIXED, "Classify", "Reply", "More actions"]);
  await lunch.getByRole("button", { name: "More actions" }).click();
  await expect(page.getByRole("menuitem", { name: "Organize hierarchy" })).toBeVisible(); // pushed into the menu, not lost
});

test("the order is kept after a reload, and the forced action stays first however the owner orders", async ({ page }) => {
  await openPage(page, "Settings");
  for (let i = 0; i < 3; i++) await page.getByRole("button", { name: "Move Forward up" }).click();
  await expect(page.getByRole("list", { name: "Action order" }).getByRole("listitem").first()).toContainText("Forward");
  await page.reload();
  await expect(page.getByRole("list", { name: "Action order" }).getByRole("listitem").first()).toContainText("Forward");

  await openPage(page, "Inbox");
  expect(await rowButtonNames(first(page, "Uncategorized"))).toEqual([...FIXED, "Classify", "Forward", "More actions"]);
  expect((await rowButtonNames(first(page, "?news")))[3]).toBe("Confirm classification");
  expect((await rowButtonNames(first(page, "job-hunt")))[3]).toBe("Apply to jobs");
});

test("an action can be moved with the keyboard alone", async ({ page }) => {
  await openPage(page, "Settings");
  const up = page.getByRole("button", { name: "Move Reply up" });
  await up.focus();
  await page.keyboard.press("Enter");
  const order = page.getByRole("list", { name: "Action order" });
  await expect(order.getByRole("listitem").nth(1)).toContainText("Reply");
  await expect(order.getByRole("listitem").nth(2)).toContainText("Organize hierarchy");
  await expect(page.getByRole("button", { name: "Move Reply down" })).toBeEnabled();
});

test("the first action cannot move up and the last cannot move down", async ({ page }) => {
  await openPage(page, "Settings");
  await expect(page.getByRole("button", { name: "Move List job postings up" })).toBeDisabled();
  await expect(page.getByRole("button", { name: "Move Propose WorkFlowy update down" })).toBeDisabled();
});

test("Confirm is the first action even after the owner makes Reply first", async ({ page }) => {
  await openPage(page, "Settings");
  await page.getByRole("button", { name: "Move Reply up" }).click();
  await page.getByRole("button", { name: "Move Reply up" }).click();
  await openPage(page, "Inbox");
  expect(await rowButtonNames(first(page, "?news"))).toEqual([...FIXED, "Confirm classification", "Reply", "More actions"]);
});
