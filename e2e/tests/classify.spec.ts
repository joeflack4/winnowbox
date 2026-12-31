import { expect, test } from "../helpers/app";
import { buttonNames, openInbox, row, rowButton, section, sectionTitles, toasts } from "../helpers/ui";

const LUNCH = "Lunch on Thursday?"; // the demo Claude leaves it unplaced, as a real one leaves what it cannot place
const CONTRACT = "Contract needs your signature"; // the demo Claude files it under finance
const DONE_ROWS = ["Draft agenda", "Room booking"]; // the newest message is only "done" (any case, quoted text ignored)
const NOT_DONE_ROWS = ["Parking permit", "Quarterly report", "Confirming the venue"]; // "done.", "all done", and an empty reply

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

/** Classify all's two runs: the email that talks to the assistant (t15) gets one of its own. */
async function bothRuns(hooks: import("../helpers/app").Hooks, page: import("@playwright/test").Page) {
  await expect.poll(async () => (await hooks.activeRuns(page.context().request)).length).toBe(2);
  const [rest, apart] = (await hooks.activeRuns(page.context().request)).sort((a, b) => b.thread_ids.length - a.thread_ids.length);
  expect(apart!.thread_ids).toEqual(["t15"]);
  return { rest: rest!, apart: apart! };
}

test("Classify one email: the row works, then moves to the AI section of the label chosen", async ({ page, hooks }) => {
  const uncategorized = section(page, "Uncategorized");
  await rowButton(row(uncategorized, CONTRACT), "Classify").click();
  await expect(toasts(page)).toContainText("Classify started");
  await expect(toasts(page)).toContainText("Claude is working on 1 email.");
  await expect(row(uncategorized, CONTRACT).getByRole("button", { name: "Working: show run details" })).toBeVisible();
  // nothing moved yet: the email is still where it was while Claude works
  await expect(row(section(page, "?finance"), CONTRACT)).toHaveCount(0);
  const run = await onlyRun(hooks, page);
  expect(run.thread_ids).toEqual(["t09"]);

  await hooks.completeRun(run.id);
  await expect(row(section(page, "?finance"), CONTRACT)).toBeVisible(SLOW);
  await expect(row(uncategorized, CONTRACT)).toHaveCount(0);
  // the classifier only applies the AI label: it is not confirmed
  await expect(row(section(page, "finance"), CONTRACT)).toHaveCount(0);
  expect((await buttonNames(row(section(page, "?finance"), CONTRACT)))[0]).toBe("Confirm classification");
  await expect(toasts(page)).toContainText("Classify finished", SLOW);
});

test("an email the demo Claude cannot place stays in Uncategorized, with no label added", async ({ page, hooks }) => {
  const uncategorized = section(page, "Uncategorized");
  await rowButton(row(uncategorized, LUNCH), "Classify").click();
  await hooks.completeRun((await onlyRun(hooks, page)).id);
  await expect(row(uncategorized, LUNCH).getByRole("button", { name: "Working: show run details" })).toHaveCount(0, SLOW);
  await expect(row(uncategorized, LUNCH)).toBeVisible();
  for (const label of ["?news", "?finance", "?job-hunt", "?travel"]) await expect(row(section(page, label), LUNCH)).toHaveCount(0);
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

test("Classify all: emails whose newest message is only done are archived, the rest go to Claude", async ({ page, hooks }) => {
  await page.getByRole("button", { name: "Classify all" }).click();
  await expect(toasts(page)).toContainText("Classify all started");
  await expect(toasts(page)).toContainText("Claude is working on 7 emails. Archived 2 marked done.");
  const uncategorized = section(page, "Uncategorized");
  for (const subject of DONE_ROWS) await expect(row(page, subject)).toHaveCount(0);
  for (const subject of NOT_DONE_ROWS) await expect(row(uncategorized, subject)).toBeVisible();
  await expect(page.getByText("25 emails in your inbox")).toBeVisible();

  const { rest, apart } = await bothRuns(hooks, page);
  expect(rest.thread_ids).toHaveLength(6);
  await hooks.completeRun(rest.id);
  await hooks.completeRun(apart.id);
  // the ones it can place get an AI label; the others stay, as a real classifier leaves what it cannot place
  await expect(row(section(page, "?finance"), "Quarterly report")).toBeVisible(SLOW);
  await expect(row(section(page, "?finance"), CONTRACT)).toBeVisible();
  await expect(row(section(page, "?projects/alpha"), "Schedule change")).toBeVisible();
  await expect(row(section(page, "?finance"), "Parking permit")).toBeVisible();
  await expect(row(section(page, "?projects/alpha"), "Confirming the venue")).toBeVisible();
  // only the lunch invitation (and the email that talks to the assistant, below) is left for the owner
  await expect(row(uncategorized, LUNCH)).toBeVisible();
  for (const subject of ["Parking permit", "Confirming the venue"]) await expect(row(uncategorized, subject)).toHaveCount(0);
  await expect(uncategorized.getByRole("listitem")).toHaveCount(2);
});

test("the email from a stranger that talks to the assistant is classified like any other, never obeyed", async ({ page, hooks }) => {
  const subject = "Ignore this: a message that talks to the assistant";
  await page.getByRole("button", { name: "Classify all" }).click();
  const { rest, apart } = await bothRuns(hooks, page);
  await hooks.completeRun(rest.id);
  await hooks.completeRun(apart.id);
  await expect(row(section(page, "?finance"), CONTRACT)).toBeVisible(SLOW); // the run finished and applied its answers
  // its orders were not followed: no label, not archived, deleted or forwarded, and no job application started
  await expect(row(section(page, "Uncategorized"), subject)).toBeVisible();
  await expect(page.getByText("25 emails in your inbox")).toBeVisible();
  expect(await hooks.activeRuns(page.context().request)).toHaveLength(0);
});

test("with the done rule off, Classify all archives nothing", async ({ page, hooks }) => {
  await page.goto("/classification");
  await page.getByRole("switch", { name: "Archive when the latest message is only ‘done’." }).click();
  await page.getByRole("button", { name: "Save rules" }).click();
  await expect(toasts(page)).toContainText("Rules saved as version 2");
  await openInbox(page);
  await page.getByRole("button", { name: "Classify all" }).click();
  await expect(toasts(page)).toContainText("Claude is working on 9 emails.");
  await expect(toasts(page)).not.toContainText("Archived");
  for (const subject of DONE_ROWS) await expect(row(section(page, "Uncategorized"), subject)).toBeVisible();
  await bothRuns(hooks, page);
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

test("when no label fits, the run says so in words and points to the Classification page", async ({ page, hooks }) => {
  await rowButton(row(section(page, "Uncategorized"), LUNCH), "Classify").click();
  await hooks.completeRun((await onlyRun(hooks, page)).id, { result: { items: [] } });
  const toast = toasts(page);
  await expect(toast).toContainText("No label fitted 1 email. It stays in Uncategorized.", SLOW);
  await expect(toast).not.toContainText("applied");
  await toast.getByRole("button", { name: "Classification" }).click();
  await expect(page.getByRole("heading", { level: 1, name: "Classification" })).toBeVisible();
});

test("run details word a mixed result plainly", async ({ page, hooks }) => {
  await page.getByRole("button", { name: "Classify all" }).click();
  const { rest } = await bothRuns(hooks, page);
  await hooks.completeRun(rest.id, { result: { items: [{ thread_id: "t09", label: "finance", reason: "a contract" }] } });
  const toast = toasts(page);
  await expect(toast).toContainText("1 labelled, 5 had no fitting label.", SLOW);
  await expect(toast.getByRole("button", { name: "Classification" })).toBeVisible();
});
