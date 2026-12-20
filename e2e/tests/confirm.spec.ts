import { expect, httpError, test } from "../helpers/app";
import { apiChange, buttonNames, checkbox, labelIds, openInbox, row, rowButton, section, sectionTitles, subjects, toasts } from "../helpers/ui";

test.beforeEach(async ({ page }) => {
  await openInbox(page);
});

const BRIEFING = "Morning briefing"; // only ?news
const COUNCIL = "Policy update from the council"; // news and ?news
const EVENT = "Event invitation and hiring news"; // ?news and ?job-hunt
const SAMPLER = "Newsletter sampler"; // only ?newsletters, and there is no label "newsletters" yet

test("Confirm is the first button in every AI section, and only there", async ({ page }) => {
  for (const ai of ["?news", "?job-hunt", "?newsletters", "?travel"]) {
    const first = section(page, ai).getByRole("listitem").first();
    expect((await buttonNames(first))[0]).toBe("Confirm classification");
  }
  for (const base of ["news", "finance", "receipts", "Uncategorized"]) {
    const first = section(page, base).getByRole("listitem").first();
    expect(await buttonNames(first)).not.toContain("Confirm classification");
  }
});

test("Confirm moves the email from ?news to news", async ({ page }) => {
  const ai = section(page, "?news");
  const base = section(page, "news");
  await expect(ai.getByRole("checkbox", { name: /^Select / })).toHaveCount(3);
  await expect(base.getByRole("checkbox", { name: /^Select / })).toHaveCount(2);
  await rowButton(row(ai, BRIEFING), "Confirm classification").click();
  await expect(toasts(page)).toContainText("Confirmed");
  await expect(row(ai, BRIEFING)).toHaveCount(0);
  await expect(ai.getByRole("checkbox", { name: /^Select / })).toHaveCount(2);
  await expect(row(base, BRIEFING)).toBeVisible();
  await expect(base.getByRole("checkbox", { name: /^Select / })).toHaveCount(3);
  // the row now has the base section's buttons: no Confirm any more
  expect(await buttonNames(row(base, BRIEFING))).not.toContain("Confirm classification");
  // and Gmail agrees: a fresh read of the inbox shows the same
  const reloaded = await (await page.request.get("/api/inbox")).json();
  const news = reloaded.sections.find((s: { title: string }) => s.title === "news");
  expect(news.thread_ids).toContain("t02");
});

test("the page shows the move only after Gmail has answered", async ({ page, holdRequest }) => {
  const held = await holdRequest(/\/api\/threads\/confirm$/, { stage: "response" });
  const ai = section(page, "?news");
  await rowButton(row(ai, BRIEFING), "Confirm classification").click();
  await expect.poll(() => held.seen()).toBe(1);
  // Gmail has already changed, but the page has not been told: the row waits where it was, marked as updating
  await expect(row(ai, BRIEFING)).toBeVisible();
  await expect(row(ai, BRIEFING).getByRole("status")).toContainText("Updating");
  await expect(rowButton(row(ai, BRIEFING), "Confirm classification")).toBeDisabled();
  await expect(checkbox(row(ai, BRIEFING))).toBeDisabled();
  await expect(row(section(page, "news"), BRIEFING)).toHaveCount(0);
  await held.release();
  await expect(row(ai, BRIEFING)).toHaveCount(0);
  await expect(row(section(page, "news"), BRIEFING)).toBeVisible();
});

test("when Gmail fails, the row stays where it was and the owner is told", async ({ page, hooks, allowConsole }) => {
  allowConsole(httpError(502, "/api/threads/confirm"));
  const ai = section(page, "?news");
  await hooks.failNext("modify_thread", "unavailable");
  await rowButton(row(ai, BRIEFING), "Confirm classification").click();
  await expect(toasts(page)).toContainText(/Could not change 1 thread|Couldn.t|failed/i);
  await expect(row(ai, BRIEFING)).toBeVisible();
  await expect(row(section(page, "news"), BRIEFING)).toHaveCount(0);
  await expect(rowButton(row(ai, BRIEFING), "Confirm classification")).toBeEnabled();
  // nothing changed in Gmail, and trying again works
  await rowButton(row(ai, BRIEFING), "Confirm classification").click();
  await expect(row(section(page, "news"), BRIEFING)).toBeVisible();
});

test("a double click confirms once", async ({ page }) => {
  const posts: string[] = [];
  page.on("request", (request) => {
    if (request.method() === "POST" && request.url().endsWith("/api/threads/confirm")) posts.push(request.postData() ?? "");
  });
  const ai = section(page, "?news");
  await rowButton(row(ai, BRIEFING), "Confirm classification").dblclick();
  await expect(row(section(page, "news"), BRIEFING)).toBeVisible();
  await expect(toasts(page).getByText("Confirmed", { exact: true })).toHaveCount(1);
  expect(posts).toHaveLength(1);
});

test("an email that has both labels just loses the AI one", async ({ page }) => {
  const ai = section(page, "?news");
  await rowButton(row(ai, COUNCIL), "Confirm classification").click();
  await expect(row(ai, COUNCIL)).toHaveCount(0);
  await expect(row(section(page, "news"), COUNCIL)).toHaveCount(1); // still once, not twice
  await expect(row(page, COUNCIL)).toHaveCount(1);
});

test("Confirm acts only on its own section: an email with two AI labels keeps the other", async ({ page }) => {
  await rowButton(row(section(page, "?news"), EVENT), "Confirm classification").click();
  await expect(row(section(page, "?news"), EVENT)).toHaveCount(0);
  await expect(row(section(page, "news"), EVENT)).toBeVisible();
  const other = row(section(page, "?job-hunt"), EVENT);
  await expect(other).toBeVisible();
  expect((await buttonNames(other))[0]).toBe("Confirm classification");
  // and confirming that one too finishes the job
  await rowButton(other, "Confirm classification").click();
  await expect(row(section(page, "job-hunt"), EVENT)).toBeVisible();
  await expect(row(page, EVENT)).toHaveCount(2); // news and job-hunt
});

test("Confirm creates the base label when it does not exist yet", async ({ page }) => {
  expect(await sectionTitles(page)).not.toContain("newsletters");
  await rowButton(row(section(page, "?newsletters"), SAMPLER), "Confirm classification").click();
  await expect(section(page, "newsletters")).toBeVisible();
  await expect(row(section(page, "newsletters"), SAMPLER)).toBeVisible();
  await expect(section(page, "?newsletters")).toHaveCount(0); // its last email left
  expect(Object.keys(await labelIds(page))).toContain("newsletters");
});

test("an email already confirmed elsewhere is left as it is and the owner is told", async ({ page }) => {
  const ids = await labelIds(page);
  // someone else (a second window) confirms it first
  const done = await apiChange(page, "/api/threads/confirm", { items: [{ thread_id: "t02", ai_label_id: ids["?news"] }] });
  expect(done.status).toBe(200);
  // this page still shows the old state
  await expect(row(section(page, "?news"), BRIEFING)).toBeVisible();
  await rowButton(row(section(page, "?news"), BRIEFING), "Confirm classification").click();
  await expect(toasts(page)).toContainText(/already up to date/);
  await expect(row(section(page, "?news"), BRIEFING)).toHaveCount(0);
  await expect(row(section(page, "news"), BRIEFING)).toBeVisible();
});

test("bulk confirm: several emails in one section", async ({ page }) => {
  const ai = section(page, "?news");
  await checkbox(row(ai, BRIEFING)).check();
  await checkbox(row(ai, COUNCIL)).check();
  const bar = page.getByRole("region", { name: "Bulk actions" });
  await expect(bar).toContainText("2 selected");
  await expect(bar.getByRole("button", { name: "Confirm classification" })).toHaveCount(1);
  await bar.getByRole("button", { name: "Confirm classification" }).click();
  await expect(row(ai, BRIEFING)).toHaveCount(0);
  await expect(row(ai, COUNCIL)).toHaveCount(0);
  await expect(row(section(page, "news"), BRIEFING)).toBeVisible();
  await expect(bar).toHaveCount(0); // the selection is cleared
});

test("bulk confirm across two AI sections confirms each in its own section", async ({ page }) => {
  await checkbox(row(section(page, "?news"), BRIEFING)).check();
  await checkbox(row(section(page, "?travel"), "Flight change notice")).check();
  const bar = page.getByRole("region", { name: "Bulk actions" });
  await bar.getByRole("button", { name: "Confirm classification" }).click();
  await expect(row(section(page, "news"), BRIEFING)).toBeVisible();
  await expect(row(section(page, "travel"), "Flight change notice")).toBeVisible();
  await expect(section(page, "?travel")).toHaveCount(0);
});

test("bulk Confirm is offered only when every checked email is in an AI section", async ({ page }) => {
  await checkbox(row(section(page, "?news"), BRIEFING)).check();
  const bar = page.getByRole("region", { name: "Bulk actions" });
  await expect(bar.getByRole("button", { name: "Confirm classification" })).toBeVisible();
  await checkbox(row(section(page, "Uncategorized"), "Lunch on Thursday?")).check();
  await expect(bar).toContainText("2 selected");
  await expect(bar.getByRole("button", { name: "Confirm classification" })).toHaveCount(0);
});

test("a failed bulk confirm leaves every row where it was and says what failed", async ({ page, hooks }) => {
  const ai = section(page, "?news");
  await checkbox(row(ai, BRIEFING)).check();
  await checkbox(row(ai, COUNCIL)).check();
  await hooks.failNext("modify_thread", "unavailable");
  await page.getByRole("region", { name: "Bulk actions" }).getByRole("button", { name: "Confirm classification" }).click();
  const bar = page.getByRole("region", { name: "Bulk actions" });
  await expect(bar.getByRole("alert")).toContainText("1 of 2 could not be changed. They stay checked.");
  // exactly one of the two moved; the other stays in ?news and stays checked
  await expect(ai.getByRole("checkbox", { name: /^Select / })).toHaveCount(2); // 3 minus the one that worked
  expect((await subjects(ai)).filter((s) => s === BRIEFING || s === COUNCIL)).toHaveLength(1);
  await expect(bar).toContainText("1 selected");
});
