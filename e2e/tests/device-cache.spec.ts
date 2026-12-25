// Mail saved in the browser, and when the app syncs (Settings).
import { expect, test } from "../helpers/app";
import { openInbox, row, section } from "../helpers/ui";
import type { Page } from "@playwright/test";

const LUNCH = "Lunch on Thursday?";
const LUNCH_TEXT = "Are you free for lunch on Thursday?";

/** Everything the browser keeps, as one string. */
const saved = (page: Page) =>
  page.evaluate(async () => {
    const db = await new Promise<IDBDatabase>((resolve, reject) => {
      const request = indexedDB.open("winnowbox-mail", 1);
      request.onsuccess = () => resolve(request.result);
      request.onerror = () => reject(request.error);
    });
    const all = await Promise.all(
      ["pages", "threads"].map((name) => new Promise((resolve) => {
        const request = db.transaction(name).objectStore(name).getAll();
        request.onsuccess = () => resolve(request.result);
      })),
    );
    db.close();
    return JSON.stringify(all) + JSON.stringify(localStorage);
  });

const choose = async (page: Page, name: string) => {
  await page.goto("/settings");
  await page.getByRole("radio", { name, exact: true }).check();
};

test("saved mail: the inbox shows before the server answers, with no email text saved", async ({ page }) => {
  await openInbox(page);
  await expect.poll(() => saved(page)).toContain(LUNCH);
  await row(page, LUNCH).getByRole("button", { name: LUNCH, exact: true }).click();
  await expect(page.getByText(LUNCH_TEXT)).toBeVisible();
  await page.waitForTimeout(800);
  expect(await saved(page)).not.toContain(LUNCH_TEXT);

  let answer = () => {};
  const held = new Promise<void>((resolve) => (answer = resolve));
  await page.route(/\/api\//, async (route) => {
    await held;
    await route.continue();
  });
  await page.reload();
  await expect(row(section(page, "Uncategorized"), LUNCH)).toBeVisible();
  // A change made in that moment waits for the session, then works.
  await row(page, LUNCH).getByRole("button", { name: /^Archive/ }).click();
  answer();
  await expect(row(page, LUNCH)).toHaveCount(0);
});

test("saved email text: an email opens before the server answers; going back to less erases it", async ({ page }) => {
  await choose(page, "Subjects, labels and email text");
  await openInbox(page);
  await expect.poll(() => saved(page), { timeout: 20_000 }).toContain(LUNCH_TEXT); // saved ahead, never opened
  await page.route(/\/api\/threads\/t08$/, () => {}); // never answers
  await row(page, LUNCH).getByRole("button", { name: LUNCH, exact: true }).click();
  await expect(page.getByText(LUNCH_TEXT)).toBeVisible();

  await choose(page, "Subjects and labels");
  await expect.poll(() => saved(page)).not.toContain(LUNCH_TEXT);
});

test("signing out erases saved mail", async ({ page, allowConsole }) => {
  allowConsole(/status of 401/);
  await choose(page, "Subjects, labels and email text");
  await openInbox(page);
  await expect.poll(() => saved(page)).toContain(LUNCH);
  await page.getByRole("button", { name: "Sign out" }).click();
  await expect(page).toHaveURL(/\/login/);
  await page.waitForTimeout(800); // a late save must not bring it back
  const left = await saved(page);
  expect(left).not.toContain(LUNCH);
  expect(left).not.toContain("owner@example.com");
});

test("manual sync: nothing syncs by itself, and the button works", async ({ page, hooks }) => {
  await choose(page, "Manual");
  let syncs = 0;
  page.on("request", (request) => (syncs += request.url().endsWith("/api/sync") ? 1 : 0));
  await page.goto("/");
  await expect(row(page, LUNCH)).toBeVisible();
  await hooks.addMessage({ thread_id: "later", from_owner: false, subject: "Came later", text: "Hi." });
  await page.evaluate(() => window.dispatchEvent(new Event("focus")));
  await page.waitForTimeout(500);
  expect(syncs).toBe(0);
  await page.getByRole("button", { name: "Sync" }).click();
  await expect(row(page, "Came later")).toBeVisible();
});

test("a change on an old picture syncs first, and stops when a new message arrived", async ({ page, hooks }) => {
  await page.clock.install();
  await openInbox(page);
  await expect(row(page, LUNCH)).toBeVisible();
  await choose(page, "Manual");
  await page.getByRole("link", { name: /Inbox/ }).first().click();
  await expect(row(page, LUNCH)).toBeVisible();
  await hooks.addMessage({ thread_id: "t08", from_owner: false, text: "Friday instead?" });
  await page.clock.fastForward("20:00");
  await row(page, LUNCH).getByRole("button", { name: /^Archive/ }).click();
  await expect(page.getByText(/A new message arrived in/).first()).toBeVisible();
  await expect(row(page, LUNCH)).toBeVisible();
  await row(page, LUNCH).getByRole("button", { name: /^Archive/ }).click();
  await expect(row(page, LUNCH)).toHaveCount(0);
});

test("signing out in one tab leaves nothing saved by another tab", async ({ page, context, allowConsole }) => {
  allowConsole(/status of 401/);
  await openInbox(page);
  const other = await context.newPage();
  await openInbox(other);
  await other.getByRole("button", { name: "Sync" }).click(); // its answer is about to be saved
  await page.getByRole("button", { name: "Sign out" }).click();
  await expect(other).toHaveURL(/\/login/);
  await page.waitForTimeout(800);
  expect(await saved(page)).not.toContain(LUNCH);
});

test("Sign out pressed before the server has answered signs out", async ({ page, allowConsole }) => {
  allowConsole(/status of 401/);
  await openInbox(page);
  await expect.poll(() => saved(page)).toContain(LUNCH);
  await page.route(/\/api\/session$/, async (route) => {
    await new Promise((resolve) => setTimeout(resolve, 1000));
    await route.continue();
  });
  await page.reload();
  await page.getByRole("button", { name: "Sign out" }).click();
  await expect(page).toHaveURL(/\/login/);
  await page.goto("/");
  await expect(page).toHaveURL(/\/login/);
});

test("an open email shows a message that a sync finds, though its saved copy counts as fresh", async ({ page, hooks }) => {
  await choose(page, "Subjects, labels and email text");
  await page.getByLabel("When I open a saved email, check Gmail again").selectOption("1440");
  await openInbox(page);
  await row(page, LUNCH).getByRole("button", { name: LUNCH, exact: true }).click();
  await expect(page.getByText(LUNCH_TEXT)).toBeVisible();
  await hooks.addMessage({ thread_id: "t08", from_owner: false, text: "Friday instead?" });
  await page.getByRole("button", { name: "Sync" }).click();
  await expect(page.getByText("Friday instead?")).toBeVisible();
});

test("a server that has just started: the change waits, the sync continues from the browser's checkpoint, once", async ({ page, allowConsole }) => {
  allowConsole(/status of 409/);
  const cold = { status: 409, json: { error: { code: "mail_not_loaded", message: "Your inbox is still being loaded." } } };
  await page.route(/\/api\/sync$/, async (route) => {
    const answer = await route.fetch();
    await route.fulfill({ json: { ...(await answer.json()), checkpoint: "signed-text" } });
  });
  await openInbox(page);
  await page.unroute(/\/api\/sync$/);

  const sent: unknown[] = [];
  let started = false;
  await page.route(/\/api\/(sync|threads\/archive)$/, async (route) => {
    const body = route.request().postDataJSON() as { checkpoint?: string };
    if (route.request().url().endsWith("/sync")) {
      sent.push(body.checkpoint ?? null);
      if (body.checkpoint === undefined) return route.fulfill(cold);
      started = true;
      const answer = await route.fetch({ postData: { full: false } });
      return route.fulfill({ response: answer });
    }
    return started ? route.continue() : route.fulfill(cold);
  });
  await row(page, LUNCH).getByRole("button", { name: /^Archive/ }).click();
  await expect(row(page, LUNCH)).toHaveCount(0);
  expect(sent).toEqual([null, "signed-text"]);
});
