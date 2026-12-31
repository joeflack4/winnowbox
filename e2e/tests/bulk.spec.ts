import { expect, httpError, test } from "../helpers/app";
import { checkbox, openInbox, openPage, row, rowButton, section, toasts } from "../helpers/ui";

const LUNCH = "Lunch on Thursday?";
const PARKING = "Parking permit";
const AGENDA = "Draft agenda";

const bar = (page: import("@playwright/test").Page) => page.getByRole("region", { name: "Bulk actions" });

test.beforeEach(async ({ page }) => {
  await openInbox(page);
});

async function select(page: import("@playwright/test").Page, ...subjects: string[]) {
  for (const subject of subjects) await checkbox(row(section(page, "Uncategorized"), subject)).check();
  await expect(bar(page)).toContainText(`${subjects.length} selected`);
}

test("the bar appears with the first checked email and goes with the last", async ({ page }) => {
  await expect(bar(page)).toHaveCount(0);
  await select(page, LUNCH);
  for (const name of ["Move to group", "Label", "Actions", "Archive", "Delete", "Clear"]) {
    await expect(bar(page).getByRole("button", { name })).toBeVisible();
  }
  await checkbox(row(section(page, "Uncategorized"), LUNCH)).uncheck();
  await expect(bar(page)).toHaveCount(0);
});

test("Clear unchecks everything", async ({ page }) => {
  await select(page, LUNCH, PARKING);
  await bar(page).getByRole("button", { name: "Clear" }).click();
  await expect(bar(page)).toHaveCount(0);
  await expect(page.getByRole("checkbox", { checked: true })).toHaveCount(0);
});

test("Move to group replaces the groups of every checked email with one", async ({ page }) => {
  await select(page, LUNCH, PARKING);
  await bar(page).getByRole("button", { name: "Move to group" }).click();
  await page.getByRole("menuitemcheckbox", { name: "news", exact: true }).click();
  await expect(toasts(page)).toContainText("Moved 2 emails to news");
  await expect(row(section(page, "news"), LUNCH)).toBeVisible();
  await expect(row(section(page, "news"), PARKING)).toBeVisible();
  await expect(row(section(page, "Uncategorized"), LUNCH)).toHaveCount(0);
  await expect(bar(page)).toHaveCount(0);
});

test("Move to group on an email with two groups leaves it in the one chosen only", async ({ page }) => {
  const subject = "Invoice 77 and its receipt";
  await checkbox(row(section(page, "finance"), subject)).check();
  await bar(page).getByRole("button", { name: "Move to group" }).click();
  await page.getByRole("menuitemcheckbox", { name: "travel", exact: true }).click();
  await expect(row(section(page, "travel"), subject)).toBeVisible();
  await expect(row(section(page, "finance"), subject)).toHaveCount(0);
  await expect(row(section(page, "receipts"), subject)).toHaveCount(0);
});

test("Archive takes the checked emails out of the inbox", async ({ page }) => {
  await select(page, LUNCH, PARKING);
  await bar(page).getByRole("button", { name: "Archive" }).click();
  await expect(toasts(page)).toContainText("Archived 2 threads");
  await expect(row(page, LUNCH)).toHaveCount(0);
  await expect(row(page, PARKING)).toHaveCount(0);
  await expect(page.getByText("25 emails in your inbox")).toBeVisible();
  const inbox = await (await page.request.get("/api/inbox")).json();
  expect(Object.keys(inbox.threads)).not.toContain("t08");
});

test("Delete asks first, and Cancel changes nothing", async ({ page }) => {
  await select(page, LUNCH, PARKING);
  await bar(page).getByRole("button", { name: "Delete" }).click();
  const ask = page.getByRole("alertdialog");
  await expect(ask).toContainText("Delete 2 emails?");
  await expect(ask).toContainText("Gmail's trash");
  await expect(ask.getByRole("button", { name: "Cancel" })).toBeFocused(); // Enter never deletes by accident
  await ask.getByRole("button", { name: "Cancel" }).click();
  await expect(ask).toHaveCount(0);
  await expect(row(page, LUNCH)).toBeVisible();
  await expect(bar(page)).toContainText("2 selected");
  expect((await (await page.request.get("/api/inbox")).json()).threads.t08).toBeTruthy();
});

test("Delete after the question moves the emails to the trash", async ({ page }) => {
  await select(page, LUNCH, PARKING);
  await bar(page).getByRole("button", { name: "Delete" }).click();
  await page.getByRole("alertdialog").getByRole("button", { name: "Delete" }).click();
  await expect(toasts(page)).toContainText("Moved to trash 2 threads");
  await expect(row(page, LUNCH)).toHaveCount(0);
  await expect(row(page, PARKING)).toHaveCount(0);
  const inbox = await (await page.request.get("/api/inbox")).json();
  expect(Object.keys(inbox.threads)).not.toContain("t08");
});

test("a double click on Delete's confirmation deletes once", async ({ page }) => {
  const posts: string[] = [];
  page.on("request", (r) => {
    if (r.method() === "POST" && r.url().endsWith("/api/threads/trash")) posts.push(r.url());
  });
  await select(page, LUNCH);
  await bar(page).getByRole("button", { name: "Delete" }).click();
  await page.getByRole("alertdialog").getByRole("button", { name: "Delete" }).dblclick();
  await expect(row(page, LUNCH)).toHaveCount(0);
  expect(posts).toHaveLength(1);
});

test("partial failure: what worked is gone, what failed stays checked with its reason", async ({ page, hooks }) => {
  await select(page, AGENDA, PARKING);
  await hooks.failNext("modify_thread", "unavailable");
  await bar(page).getByRole("button", { name: "Archive" }).click();
  await expect(bar(page).getByRole("alert")).toContainText("1 of 2 could not be changed. They stay checked.");
  await expect(bar(page)).toContainText("1 selected");
  await expect(toasts(page)).toContainText(/Archived 1 of 2; 1 failed/);
  // exactly one of the two rows is still on the page, and it is the checked one
  const remaining = page.getByRole("checkbox", { name: new RegExp(`^Select (${AGENDA}|${PARKING})$`) });
  await expect(remaining).toHaveCount(1);
  await expect(remaining).toBeChecked();
  // the failed email can be retried and then it goes too
  await bar(page).getByRole("button", { name: "Archive" }).click();
  await expect(remaining).toHaveCount(0);
});

test("when the whole request fails, nothing changes and the selection is kept", async ({ page, hooks, allowConsole }) => {
  allowConsole(httpError(502, "/api/threads/move"));
  await select(page, LUNCH);
  await hooks.failNext("list_labels", "unavailable"); // moving needs the labels first
  await hooks.failNext("modify_thread", "unavailable");
  await bar(page).getByRole("button", { name: "Move to group" }).click();
  await page.getByRole("menuitemcheckbox", { name: "news", exact: true }).click();
  await expect(bar(page).getByRole("alert")).toBeVisible();
  await expect(row(section(page, "Uncategorized"), LUNCH)).toBeVisible();
  await expect(bar(page)).toContainText("1 selected");
});

test("while a bulk change is in flight every control is off and nothing is shown as done", async ({ page, holdRequest }) => {
  const held = await holdRequest(/\/api\/threads\/archive$/, { stage: "response" });
  await select(page, LUNCH, PARKING);
  await bar(page).getByRole("button", { name: "Archive" }).click();
  await expect.poll(() => held.seen()).toBe(1);
  await expect(bar(page).getByRole("button", { name: "Archive" })).toBeDisabled();
  await expect(bar(page).getByRole("button", { name: "Delete" })).toBeDisabled();
  await expect(bar(page).getByRole("button", { name: "Move to group" })).toBeDisabled();
  await expect(row(section(page, "Uncategorized"), LUNCH)).toBeVisible(); // Gmail has it, the page has not heard yet
  await held.release();
  await expect(row(page, LUNCH)).toHaveCount(0);
});

test("the Actions menu offers what every checked email allows, and no more", async ({ page }) => {
  await select(page, LUNCH, PARKING);
  await bar(page).getByRole("button", { name: "Actions" }).click();
  await expect(page.getByRole("menuitem", { name: "Classify" })).toBeVisible();
  await expect(page.getByRole("menuitem", { name: "Organize hierarchy" })).toBeVisible();
  await expect(page.getByRole("menuitem", { name: "Apply to jobs" })).toHaveCount(0); // one email at a time
  await expect(page.getByRole("menuitem", { name: "Classify all" })).toHaveCount(0); // a button of the top bar
  await page.keyboard.press("Escape");
  // mixing in an email from a section without Classify drops it
  await checkbox(row(section(page, "news"), "Weekly roundup: ten links worth your time")).check();
  await bar(page).getByRole("button", { name: "Actions" }).click();
  await expect(page.getByRole("menuitem", { name: "Classify" })).toHaveCount(0);
  await expect(page.getByRole("menuitem", { name: "Organize hierarchy" })).toBeVisible();
});

test("a skill action on several emails starts one run for all of them", async ({ page, hooks }) => {
  await hooks.freezeClock();
  await select(page, LUNCH, PARKING);
  await bar(page).getByRole("button", { name: "Actions" }).click();
  await page.getByRole("menuitem", { name: "Classify" }).click();
  await expect(toasts(page)).toContainText("Classify started");
  await expect(toasts(page)).toContainText("Claude is working on 2 emails.");
  const runs = await hooks.activeRuns(page.context().request);
  expect(runs).toHaveLength(1);
  expect([...runs[0]!.thread_ids].sort()).toEqual(["t08", "t11"]);
});

test("a group's header box selects or deselects all of its emails and leaves other groups alone", async ({ page }) => {
  const uncategorized = section(page, "Uncategorized");
  const all = uncategorized.getByRole("checkbox", { name: "All emails in Uncategorized" });
  const rows = uncategorized.getByRole("checkbox", { name: /^Select / });
  const total = await rows.count();
  // one email ticked in another group first
  const news = section(page, "news");
  await news.getByRole("checkbox", { name: /^Select / }).first().check();
  await all.check();
  for (let i = 0; i < total; i++) await expect(rows.nth(i)).toBeChecked();
  await expect(bar(page)).toContainText(`${total + 1} selected`);
  // one row off: the box shows "some"
  await rows.first().uncheck();
  await expect(all).toHaveJSProperty("indeterminate", true);
  // a click while only some are on selects the rest, a click while all are on clears them
  await all.click();
  await expect(all).toBeChecked();
  await all.click();
  for (let i = 0; i < total; i++) await expect(rows.nth(i)).not.toBeChecked();
  await expect(bar(page)).toContainText("1 selected"); // the news email is still ticked
});

test("a row's ... menu and the bar's Actions menu list the same actions for the same email", async ({ page }) => {
  const digest = row(section(page, "job-hunt"), "Your daily job matches");
  const names = (menu: import("@playwright/test").Locator) =>
    menu.getByRole("menuitem").evaluateAll((items) => items.map((item) => item.querySelector("span.flex-1")?.textContent ?? ""));
  await rowButton(digest, "More actions").click();
  const fromRow = (await names(page.getByRole("menu"))).filter((name) => !["Label…", "Archive", "Delete"].includes(name));
  await page.keyboard.press("Escape");
  await checkbox(digest).check();
  await bar(page).getByRole("button", { name: /^Actions/ }).click();
  const fromBar = await names(page.getByRole("menu"));
  expect(fromRow).toContain("Apply to jobs");
  expect(fromBar).toEqual(fromRow);
  // what can't run on many emails is listed off, with the reason
  await expect(page.getByRole("menuitem", { name: /Apply to jobs/ })).toHaveAttribute("data-disabled", "");
});

test("an action set to one email at a time says how many AI calls it takes, then makes a run for each", async ({ page, hooks }) => {
  await openPage(page, "Actions");
  await page.getByRole("button", { name: "New action" }).click();
  const form = page.getByRole("dialog");
  await form.getByLabel("Label").first().fill("Mine");
  await form.getByRole("combobox", { name: "Skill" }).fill("my-skill");
  await form.getByRole("radio", { name: /^One email at a time/ }).check();
  await form.getByRole("button", { name: "Create action" }).click();
  await expect(form).toHaveCount(0);

  await openInbox(page);
  await hooks.freezeClock();
  const boxes = section(page, "Uncategorized").getByRole("checkbox", { name: /^Select / });
  for (let i = 0; i < 4; i += 1) await boxes.nth(i).check();
  await bar(page).getByRole("button", { name: "Actions" }).click();
  await page.getByRole("menuitem", { name: "Mine" }).click();
  const question = page.getByRole("alertdialog", { name: "Run Mine on 4 emails?" });
  await expect(question).toContainText("This takes 4 AI calls, one for each email.");
  await question.getByRole("button", { name: "Run" }).click();
  await expect(toasts(page)).toContainText("Mine started");
  const runs = await hooks.activeRuns(page.context().request);
  expect(runs.map((run) => run.thread_ids.length)).toEqual([1, 1, 1, 1]);
});
