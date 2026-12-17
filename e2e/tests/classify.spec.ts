import { expect, test } from "../helpers/app";
import { buttonNames, openInbox, row, rowButton, section, sectionTitles, toasts } from "../helpers/ui";

const LUNCH = "Lunch on Thursday?";
const DONE_ROWS = ["Draft agenda", "Room booking"]; // owner's last reply is only "done" (any case, quoted text ignored)
const NOT_DONE_ROWS = ["Parking permit", "Quarterly report", "Empty reply"]; // "done.", "all done", and an empty reply

// The demo runner finishes by itself after a few seconds. Freezing the clock lets each test decide when.
test.beforeEach(async ({ page, hooks }) => {
  await hooks.freezeClock();
  await openInbox(page);
});

const SLOW = { timeout: 20_000 };

async function onlyRun(hooks: import("../helpers/app").Hooks, page: import("@playwright/test").Page) {
  await expect.poll(async () => (await hooks.activeRuns(page.context().request)).length).toBe(1);
  return (await hooks.activeRuns(page.context().request))[0]!;
}

test("Classify one email: the row works, then moves to the AI section of the label chosen", async ({ page, hooks }) => {
  const uncategorized = section(page, "Uncategorized");
  await rowButton(row(uncategorized, LUNCH), "Classify").click();
  await expect(toasts(page)).toContainText("Classify started");
  await expect(toasts(page)).toContainText("Claude is working on 1 email.");
  await expect(row(uncategorized, LUNCH).getByRole("button", { name: "Working: show run details" })).toBeVisible();
  // nothing moved yet: the email is still where it was while Claude works
  await expect(row(section(page, "?news"), LUNCH)).toHaveCount(0);
  const run = await onlyRun(hooks, page);
  expect(run.thread_ids).toEqual(["t08"]);

  await hooks.completeRun(run.id);
  await expect(row(section(page, "?news"), LUNCH)).toBeVisible(SLOW);
  await expect(row(uncategorized, LUNCH)).toHaveCount(0);
  // the classifier only applies the AI label: it is not confirmed
  await expect(row(section(page, "news"), LUNCH)).toHaveCount(0);
  expect((await buttonNames(row(section(page, "?news"), LUNCH)))[0]).toBe("Confirm classification");
  await expect(toasts(page)).toContainText("Classify finished", SLOW);
});

test("Classify makes the AI label when it does not exist yet", async ({ page, hooks }) => {
  expect(await sectionTitles(page)).not.toContain("?receipts");
  await rowButton(row(section(page, "Uncategorized"), LUNCH), "Classify").click();
  const run = await onlyRun(hooks, page);
  await hooks.completeRun(run.id, { result: { items: [{ thread_id: "t08", label: "receipts", reason: "looks like one" }] } });
  await expect(section(page, "?receipts")).toBeVisible(SLOW);
  await expect(row(section(page, "?receipts"), LUNCH)).toBeVisible();
  expect(await sectionTitles(page)).toContain("?receipts");
  // the base section is untouched
  await expect(row(section(page, "receipts"), LUNCH)).toHaveCount(0);
});

test("a label that does not exist is not made up by the classifier unless the owner allows it", async ({ page, hooks }) => {
  await rowButton(row(section(page, "Uncategorized"), LUNCH), "Classify").click();
  const run = await onlyRun(hooks, page);
  await hooks.completeRun(run.id, { result: { items: [{ thread_id: "t08", label: "brand-new-idea", reason: "guess" }] } });
  await expect(row(section(page, "Uncategorized"), LUNCH).getByRole("button", { name: "Working: show run details" })).toHaveCount(0, SLOW);
  expect(await sectionTitles(page)).not.toContain("?brand-new-idea");
  await expect(row(section(page, "Uncategorized"), LUNCH)).toBeVisible();
});

test("a double click on Classify starts one run", async ({ page, hooks }) => {
  const posts: string[] = [];
  page.on("request", (r) => {
    if (r.method() === "POST" && /\/api\/actions\/[^/]+\/run$/.test(r.url())) posts.push(r.url());
  });
  await rowButton(row(section(page, "Uncategorized"), LUNCH), "Classify").dblclick();
  await expect(toasts(page)).toContainText("Classify started");
  await onlyRun(hooks, page);
  expect(posts).toHaveLength(1);
  expect(await hooks.activeRuns(page.context().request)).toHaveLength(1);
});

test("Classify all: emails whose last reply is only done are archived, the rest go to Claude", async ({ page, hooks }) => {
  await page.getByRole("button", { name: "Classify all" }).click();
  await expect(toasts(page)).toContainText("Classify all started");
  await expect(toasts(page)).toContainText("Claude is working on 7 emails. Archived 2 marked done.");
  const uncategorized = section(page, "Uncategorized");
  for (const subject of DONE_ROWS) await expect(row(page, subject)).toHaveCount(0);
  for (const subject of NOT_DONE_ROWS) await expect(row(uncategorized, subject)).toBeVisible();
  await expect(page.getByText("25 emails in your inbox")).toBeVisible();

  const run = await onlyRun(hooks, page);
  expect(run.thread_ids).toHaveLength(7);
  await hooks.completeRun(run.id);
  await expect(uncategorized).toContainText("Nothing to sort", SLOW);
  await expect(section(page, "?news").getByRole("checkbox")).toHaveCount(3 + 7);
});

test("the email from a stranger that talks to the assistant is classified like any other, never obeyed", async ({ page, hooks }) => {
  const subject = "Ignore this: a message that talks to the assistant";
  await page.getByRole("button", { name: "Classify all" }).click();
  const run = await onlyRun(hooks, page);
  expect(run.thread_ids).toContain("t15");
  await hooks.completeRun(run.id);
  await expect(row(section(page, "?news"), subject)).toBeVisible(SLOW);
  // it was not archived, deleted or forwarded: the inbox is whole
  await expect(page.getByText("25 emails in your inbox")).toBeVisible();
});

test("with the done rule off, Classify all archives nothing", async ({ page, hooks }) => {
  await page.goto("/classification");
  await page.getByRole("switch", { name: "Archive when my last reply is only ‘done’." }).click();
  await page.getByRole("button", { name: "Save rules" }).click();
  await expect(toasts(page)).toContainText("Rules saved as version 2");
  await openInbox(page);
  await page.getByRole("button", { name: "Classify all" }).click();
  await expect(toasts(page)).toContainText("Claude is working on 9 emails.");
  await expect(toasts(page)).not.toContainText("Archived");
  for (const subject of DONE_ROWS) await expect(row(section(page, "Uncategorized"), subject)).toBeVisible();
  await onlyRun(hooks, page);
});

test("Classify is only on emails in Uncategorized", async ({ page }) => {
  for (const label of ["news", "?news", "finance", "job-hunt", "?job-hunt", "receipts", "Family"]) {
    const first = section(page, label).getByRole("listitem").first();
    expect(await buttonNames(first)).not.toContain("Classify");
  }
  const rows = section(page, "Uncategorized").getByRole("listitem");
  const count = await rows.count();
  for (let i = 0; i < count; i++) expect((await buttonNames(rows.nth(i)))[0]).toBe("Classify");
});

test("the run's details open from the working badge, and Stop waiting ends the wait", async ({ page, hooks }) => {
  const lunch = row(section(page, "Uncategorized"), LUNCH);
  await rowButton(lunch, "Classify").click();
  await onlyRun(hooks, page);
  await lunch.getByRole("button", { name: "Working: show run details" }).click();
  const dialog = page.getByRole("dialog", { name: "Classify" });
  await expect(dialog).toContainText("1 email");
  await expect(dialog).toContainText("Cancel stops waiting here");
  await dialog.getByRole("button", { name: "Stop waiting" }).click();
  await expect(dialog).toContainText("Cancelled");
  await dialog.getByRole("button", { name: "Close" }).click();
  await expect(lunch.getByRole("button", { name: "Working: show run details" })).toHaveCount(0, SLOW);
  await expect(lunch).toBeVisible();
});
