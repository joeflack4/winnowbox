import { expect, test } from "../helpers/app";
import { buttonNames, openInbox, openPage, row, section } from "../helpers/ui";

const first = (page: import("@playwright/test").Page, label: string) => section(page, label).getByRole("listitem").first();

test("a row shows five buttons, then an ellipsis whose menu lists every action with its icon", async ({ page }) => {
  await openInbox(page);
  const lunch = row(section(page, "Uncategorized"), "Lunch on Thursday?");
  const names = await buttonNames(lunch);
  expect(names).toEqual(["Classify", "Archive", "Delete", "Organize hierarchy", "Reply", "More actions"]);

  await lunch.getByRole("button", { name: "More actions" }).click();
  const items = page.getByRole("menuitem");
  // all six, including the five already shown
  await expect(items).toHaveText([/Classify/, /Archive/, /Delete/, /Organize hierarchy/, /Reply/, /Forward/]);
  for (const item of await items.all()) await expect(item.locator("svg")).toHaveCount(1); // an icon with each label
});

test("the ellipsis is absent when five actions are all there is", async ({ page }) => {
  await openInbox(page);
  const roundup = row(section(page, "news"), "Weekly roundup: ten links worth your time");
  expect(await buttonNames(roundup)).toEqual(["Archive", "Delete", "Organize hierarchy", "Reply", "Forward"]);
});

test("a forced action takes one of the five places in its section", async ({ page }) => {
  await openInbox(page);
  expect(await buttonNames(first(page, "?news"))).toEqual(["Confirm classification", "Archive", "Delete", "Organize hierarchy", "Reply", "More actions"]);
  // ?job-hunt: Confirm first and no Apply to jobs until the label is confirmed; List job postings shows in both
  expect(await buttonNames(first(page, "?job-hunt"))).toEqual([
    "Confirm classification",
    "Archive",
    "Delete",
    "List job postings",
    "Organize hierarchy",
    "More actions",
  ]);
  expect(await buttonNames(first(page, "job-hunt"))).toEqual(["Apply to jobs", "Archive", "Delete", "List job postings", "Organize hierarchy", "More actions"]);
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
  await expect(page.getByRole("menuitem", { name: "Forward" })).toBeFocused();
  await page.keyboard.press("Enter");
  await expect(lunch.getByRole("region", { name: "Thread: Lunch on Thursday?" }).getByRole("region", { name: "Forward", exact: true })).toBeVisible();
});

test("Settings marks the first five as buttons and the rest as menu only", async ({ page }) => {
  await openPage(page, "Settings");
  const order = page.getByRole("list", { name: "Action order" });
  const shown = order.getByRole("listitem").filter({ hasText: "Shown as buttons" });
  await expect(shown).toHaveCount(5);
  await expect(order.getByRole("listitem").filter({ hasText: "Forward" })).not.toContainText("Shown as buttons");
  // the forced ones are in their own group, and cannot be moved
  const always = page.getByRole("list", { name: "Always first" });
  await expect(always.getByRole("listitem")).toHaveText([/Confirm classification/, /Classify/, /Apply to jobs/, /Classify all/]);
  await expect(always.getByRole("button")).toHaveCount(0);
});

test("moving an action up in Settings changes the buttons on every row", async ({ page }) => {
  await openPage(page, "Settings");
  await page.getByRole("button", { name: "Move Forward up" }).click();
  const order = page.getByRole("list", { name: "Action order" });
  await expect(order.getByRole("listitem").nth(4)).toContainText("Forward");
  await expect(order.getByRole("listitem").nth(4)).toContainText("Shown as buttons");
  await expect(order.getByRole("listitem").nth(5)).toContainText("Reply");
  await expect(order.getByRole("listitem").nth(5)).not.toContainText("Shown as buttons");

  await openPage(page, "Inbox");
  const lunch = row(section(page, "Uncategorized"), "Lunch on Thursday?");
  expect(await buttonNames(lunch)).toEqual(["Classify", "Archive", "Delete", "Organize hierarchy", "Forward", "More actions"]);
  await lunch.getByRole("button", { name: "More actions" }).click();
  await expect(page.getByRole("menuitem", { name: "Reply" })).toBeVisible(); // pushed into the menu, not lost
});

test("the order is kept after a reload, and the forced action stays first however the owner orders", async ({ page }) => {
  await openPage(page, "Settings");
  for (let i = 0; i < 3; i++) await page.getByRole("button", { name: "Move Organize hierarchy up" }).click();
  await expect(page.getByRole("list", { name: "Action order" }).getByRole("listitem").first()).toContainText("Organize hierarchy");
  await page.reload();
  await expect(page.getByRole("list", { name: "Action order" }).getByRole("listitem").first()).toContainText("Organize hierarchy");

  await openPage(page, "Inbox");
  expect(await buttonNames(first(page, "Uncategorized"))).toEqual(["Classify", "Organize hierarchy", "Archive", "Delete", "Reply", "More actions"]);
  expect((await buttonNames(first(page, "?news")))[0]).toBe("Confirm classification");
  expect((await buttonNames(first(page, "job-hunt")))[0]).toBe("Apply to jobs");
});

test("an action can be moved with the keyboard alone", async ({ page }) => {
  await openPage(page, "Settings");
  const down = page.getByRole("button", { name: "Move Archive down" });
  await down.focus();
  await page.keyboard.press("Enter");
  const order = page.getByRole("list", { name: "Action order" });
  await expect(order.getByRole("listitem").first()).toContainText("Delete");
  await expect(order.getByRole("listitem").nth(1)).toContainText("Archive");
  await expect(page.getByRole("button", { name: "Move Archive up" })).toBeEnabled();
});

test("the first action cannot move up and the last cannot move down", async ({ page }) => {
  await openPage(page, "Settings");
  await expect(page.getByRole("button", { name: "Move Archive up" })).toBeDisabled();
  await expect(page.getByRole("button", { name: "Move Propose WorkFlowy update down" })).toBeDisabled();
});

test("Confirm is the first button even after the owner makes Delete first", async ({ page }) => {
  await openPage(page, "Settings");
  await page.getByRole("button", { name: "Move Delete up" }).click();
  await openPage(page, "Inbox");
  expect(await buttonNames(first(page, "?news"))).toEqual(["Confirm classification", "Delete", "Archive", "Organize hierarchy", "Reply", "More actions"]);
});
