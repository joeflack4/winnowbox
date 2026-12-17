// The Archive and Delete buttons on one row (the bulk bar versions are in bulk.spec.ts).
import { expect, httpError, test } from "../helpers/app";
import { checkbox, openInbox, openRowMenu, row, rowButton, section, toasts } from "../helpers/ui";

/** Delete is the last item of the row's ellipsis menu. */
async function deleteFromMenu(page: import("@playwright/test").Page, lunch: import("@playwright/test").Locator): Promise<void> {
  const menu = await openRowMenu(page, lunch);
  await menu.getByRole("menuitem", { name: "Delete" }).click();
}

const LUNCH = "Lunch on Thursday?";

test.beforeEach(async ({ page }) => {
  await openInbox(page);
});

test("Archive takes the email out of the inbox, and Gmail agrees", async ({ page }) => {
  await rowButton(row(section(page, "Uncategorized"), LUNCH), "Archive").click();
  await expect(toasts(page)).toContainText("Archived");
  await expect(row(page, LUNCH)).toHaveCount(0);
  await expect(page.getByText("26 emails in your inbox")).toBeVisible();
  expect((await (await page.request.get("/api/inbox")).json()).threads.t08).toBeUndefined();
});

test("the row waits for Gmail: marked as updating and locked until the answer arrives", async ({ page, holdRequest }) => {
  const held = await holdRequest(/\/api\/threads\/archive$/, { stage: "response" });
  const lunch = row(section(page, "Uncategorized"), LUNCH);
  await rowButton(lunch, "Archive").click();
  await expect.poll(() => held.seen()).toBe(1);
  await expect(lunch).toBeVisible(); // Gmail has archived it, but the page has not been told
  await expect(lunch.getByRole("status")).toContainText("Updating");
  await expect(rowButton(lunch, "Archive")).toBeDisabled();
  await expect(rowButton(lunch, "More actions")).toBeDisabled();
  await expect(checkbox(lunch)).toBeDisabled();
  await held.release();
  await expect(row(page, LUNCH)).toHaveCount(0);
});

test("when Gmail refuses, the row is exactly as it was, and says why", async ({ page, hooks, allowConsole }) => {
  allowConsole(httpError(502, "/api/threads/archive"));
  const lunch = row(section(page, "Uncategorized"), LUNCH);
  await hooks.failNext("modify_thread", "unavailable");
  await rowButton(lunch, "Archive").click();
  await expect(toasts(page)).toContainText(/Could not change 1 thread/);
  await expect(lunch).toBeVisible();
  await expect(lunch.getByRole("status")).toHaveCount(0); // no longer updating
  await expect(rowButton(lunch, "Archive")).toBeEnabled();
  await expect(checkbox(lunch)).toBeEnabled();
  await expect(page.getByText("27 emails in your inbox")).toBeVisible();
  // and it can be tried again
  await rowButton(lunch, "Archive").click();
  await expect(row(page, LUNCH)).toHaveCount(0);
});

test("Delete asks first and the question names what it does", async ({ page }) => {
  const lunch = row(section(page, "Uncategorized"), LUNCH);
  await deleteFromMenu(page, lunch);
  const ask = page.getByRole("alertdialog", { name: "Delete this email?" });
  await expect(ask).toContainText("It moves to Gmail's trash");
  await ask.getByRole("button", { name: "Cancel" }).click();
  await expect(lunch).toBeVisible();
  await expect(toasts(page)).not.toContainText("trash");
  expect((await (await page.request.get("/api/inbox")).json()).threads.t08).toBeTruthy();
});

test("Delete after the question moves it to the trash, once, even on a double click", async ({ page }) => {
  const posts: string[] = [];
  page.on("request", (r) => {
    if (r.method() === "POST" && r.url().endsWith("/api/threads/trash")) posts.push(r.url());
  });
  await deleteFromMenu(page, row(section(page, "Uncategorized"), LUNCH));
  await page.getByRole("alertdialog").getByRole("button", { name: "Delete" }).dblclick();
  await expect(toasts(page)).toContainText("Moved to trash");
  await expect(row(page, LUNCH)).toHaveCount(0);
  expect(posts).toHaveLength(1);
  expect((await (await page.request.get("/api/inbox")).json()).threads.t08).toBeUndefined();
});

test("Delete that Gmail refuses leaves the row and says so", async ({ page, hooks, allowConsole }) => {
  allowConsole(httpError(502, "/api/threads/trash"));
  const lunch = row(section(page, "Uncategorized"), LUNCH);
  await deleteFromMenu(page, lunch);
  await hooks.failNext("trash_thread", "unavailable");
  await page.getByRole("alertdialog").getByRole("button", { name: "Delete" }).click();
  await expect(toasts(page)).toContainText(/Could not change 1 thread/);
  await expect(lunch).toBeVisible();
});

test("an email in two sections leaves both when archived from one", async ({ page }) => {
  const subject = "Invoice 77 and its receipt";
  await rowButton(row(section(page, "finance"), subject), "Archive").click();
  await expect(row(page, subject)).toHaveCount(0);
});
