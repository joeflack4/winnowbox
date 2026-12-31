// A model on the person's own computer (web/src/features/local-ai), against a stand-in for Ollama and LM Studio.
// What the owner does: set it up in Settings, run a skill and Fresh Start, and read what went wrong.
import type { Page } from "@playwright/test";
import { expect, httpError, PASSWORD, test } from "../helpers/app";
import { LocalModel } from "../helpers/local-model";
import { openInbox, openRowMenu, row, toasts } from "../helpers/ui";

const LUNCH = "Lunch on Thursday?";

test.use({ otherOrigins: ["http://127.0.0.1:"] });

let model: LocalModel;
test.beforeEach(async ({ baseURL }) => {
  model = new LocalModel(new URL(baseURL ?? "").origin);
  await model.start();
});
test.afterEach(() => model.stop());

const card = (page: Page) => page.getByRole("region", { name: "AI on your own computer" });

async function test_(page: Page, port: number = model.port): Promise<void> {
  await card(page).getByLabel("Port on this computer").fill(String(port));
  await card(page).getByRole("button", { name: "Test" }).click();
}

/** Settings: choose the model, and add the skill as a button. */
async function setUp(page: Page): Promise<void> {
  await openInbox(page);
  await page.goto("/settings");
  await test_(page);
  await card(page).getByRole("button", { name: "Use this model" }).click();
  await expect(card(page)).toContainText("qwen3.5:4b on this computer is in use");
  await page.goto("/skills");
  const skill = page.getByRole("listitem", { name: "Draft a reply" });
  await skill.getByRole("button", { name: "Add as a button" }).click();
  await expect(skill.getByText("Added")).toBeVisible();
  await page.goto("/");
}

async function draftReply(page: Page): Promise<void> {
  const menu = await openRowMenu(page, row(page, LUNCH).first());
  await menu.getByRole("menuitem", { name: "Draft a reply" }).click();
}

const activity = (page: Page) => page.getByRole("region", { name: "Your computer's model" });

test("local AI: set up, run a skill and Fresh Start, and no email text goes anywhere else", async ({ page, baseURL }) => {
  const origin = new URL(baseURL ?? "").origin;
  const requests: { url: string; body: string }[] = [];
  page.on("request", (request) => requests.push({ url: request.url(), body: request.postData() ?? "" }));

  await openInbox(page);
  await page.goto("/settings");
  await expect(card(page)).toContainText(`launchctl setenv OLLAMA_ORIGINS "${origin}"`);
  await expect(card(page)).not.toContainText("*");
  await test_(page);
  // Cloud models and embedding models are not offered.
  await expect(card(page).getByLabel("Model").locator("option")).toHaveText(["qwen3.5:4b (suggested)"]);
  await setUp(page);

  await draftReply(page);
  const answer = page.getByRole("dialog").getByTestId("skill-answer");
  await expect(answer).toContainText("A draft from the model on this computer");
  await page.getByRole("dialog").getByRole("button", { name: "Close" }).click();
  expect(model.asked()).toHaveLength(1);
  const sent = model.asked()[0]!;
  expect(sent.body).toContain("Are you free for lunch on Thursday?");
  expect(sent.headers.cookie).toBeUndefined();
  expect(sent.headers.referer).toBeUndefined();

  await page.goto("/fresh-start");
  await expect(page.getByText("read by the model on your own computer")).toBeVisible();
  await page.getByRole("button", { name: "Start" }).click();
  await expect(page.getByRole("heading", { name: "Done reading" })).toBeVisible({ timeout: 20_000 });
  await expect(page.getByTestId("proposal").first()).toBeVisible();
  expect(model.asked().length).toBeGreaterThan(1);

  // The browser spoke to Winnowbox and to this computer only, and no email's text went back to Winnowbox.
  for (const request of requests) expect(request.url.startsWith(origin) || request.url.startsWith("http://127.0.0.1:") || /^(data|blob):/.test(request.url)).toBe(true);
  for (const request of requests.filter((r) => r.url.startsWith(origin))) expect(request.body).not.toContain("Are you free for lunch on Thursday?");
});

test("local AI: more emails than a laptop should read at once go in several jobs, one after another", async ({ page }) => {
  await setUp(page);
  await page.goto("/skills");
  const skill = page.getByRole("listitem", { name: "What needs me" });
  await skill.getByRole("button", { name: "Add as a button" }).click();
  await expect(skill.getByText("Added")).toBeVisible();
  await openInbox(page);
  const boxes = page.getByRole("checkbox", { name: /^Select / });
  for (let i = 0; i < 7; i += 1) await boxes.nth(i).check();
  await page.getByRole("region", { name: "Bulk actions" }).getByRole("button", { name: "Actions" }).click();
  await page.getByRole("menuitem", { name: "What needs me" }).click();
  const answer = page.getByRole("dialog").getByTestId("skill-answer");
  await expect(answer).toContainText("Look at:", { timeout: 20_000 });
  await page.getByRole("dialog").getByRole("button", { name: "Close" }).click();
  await expect(answer).toContainText("Look at:"); // the second job's answer takes its place
  expect(model.asked().map((r) => (JSON.parse(JSON.parse(r.body).messages[1].content) as { emails: unknown[] }).emails.length)).toEqual([5, 2]);
});

test("local AI: each way it can fail is said in its own words, and a late answer is never taken", async ({ page, allowConsole }) => {
  // The browser's own lines for requests that are meant to fail here.
  allowConsole(/blocked by CORS policy|net::ERR_|status of 40[13] /);
  allowConsole(httpError(409, "/answer"));
  await setUp(page);

  model.behaviour = "broken";
  await draftReply(page);
  await expect(activity(page).getByRole("alert")).toContainText("answer couldn't be used");
  expect(model.asked()).toHaveLength(2); // asked once more, and no more than that
  await activity(page).getByRole("button", { name: "Dismiss" }).click();

  model.behaviour = "cut";
  await draftReply(page);
  await expect(activity(page).getByRole("alert")).toContainText("too much text");
  await activity(page).getByRole("button", { name: "Dismiss" }).click();

  model.behaviour = "answers";
  model.delay = 20_000;
  await draftReply(page);
  await expect(activity(page).getByRole("status")).toContainText("Your computer is reading");
  await activity(page).getByRole("button", { name: "Cancel" }).click();
  await expect(activity(page)).toHaveCount(0);
  model.delay = 0;

  await page.goto("/settings");
  model.behaviour = "closed";
  await test_(page);
  await expect(card(page).getByRole("alert")).toContainText("isn't letting this site in");
  model.behaviour = "key";
  await test_(page);
  await expect(card(page).getByRole("alert")).toContainText("wants a key");
  await model.stop();
  await test_(page);
  await expect(card(page).getByRole("alert")).toContainText("Nothing answered on port");
});

test.describe("in Safari", () => {
  test.use({ userAgent: "Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) AppleWebKit/605.1.15 (KHTML, like Gecko) Version/18.0 Safari/605.1.15" });

  test("local AI says it can't work in this browser", async ({ page }) => {
    await openInbox(page);
    await page.goto("/settings");
    await expect(card(page)).toContainText("Safari blocks it");
    await expect(card(page).getByRole("button", { name: "Test" })).toHaveCount(0);
  });
});

test.describe("Classify on a model on your own computer", () => {
  test.use({ signedIn: false });

  test("a new account sets up its computer, Classify all says how many requests, goes five at a time, and stops when told", async ({ page }) => {
    test.setTimeout(120_000); // the whole sample inbox, a few emails at a time
    await page.goto("/signup");
    await page.getByLabel("Email").fill("local-sorter@example.com");
    await page.getByLabel("Password", { exact: true }).fill(PASSWORD);
    await page.getByRole("checkbox", { name: /inbox/i }).check();
    await page.getByRole("button", { name: "Create account" }).click();
    const nav = page.getByRole("navigation", { name: "Main" });
    await nav.getByRole("link", { name: "Settings" }).click();
    await test_(page);
    await card(page).getByRole("button", { name: "Use this model" }).click();
    await expect(card(page)).toContainText("qwen3.5:4b on this computer is in use");
    await nav.getByRole("link", { name: "Inbox" }).click();

    // Two ticked emails: one request to the computer, and no question first.
    const boxes = page.getByRole("checkbox", { name: /^Select / });
    await boxes.nth(0).check();
    await boxes.nth(1).check();
    await page.getByRole("region", { name: "Bulk actions" }).getByRole("button", { name: "Actions" }).click();
    await page.getByRole("menuitem", { name: /^Classify/ }).click();
    await expect(toasts(page)).toContainText(/to confirm|marked done/);

    model.delay = 700;
    const all = page.getByRole("button", { name: "Classify all" });
    await all.click();
    const question = page.getByRole("alertdialog", { name: "Classify all with your computer's model?" });
    await expect(question).toContainText(/\d+ emails, about \d+ requests to your computer.*shows after the first answers/);
    await expect(question).not.toContainText(/\$|limit/);
    const before = model.asked().length;
    await question.getByRole("button", { name: "Classify all" }).click();
    expect(before).toBeLessThanOrEqual(1);
    // Progress, with the time left once an answer has come.
    await expect(page.getByText(/\d+ left, (less than a minute|about \d+ min|\d+m)/).filter({ visible: true }).first()).toBeVisible({ timeout: 15_000 });
    // Nothing in the header pushes the page sideways, on a narrow phone or a small laptop screen.
    const size = page.viewportSize()!;
    for (const width of [360, 1024, size.width]) {
      await page.setViewportSize({ width, height: size.height });
      await expect(page.getByRole("button", { name: "Sign out" })).toBeInViewport({ ratio: 1 });
      expect(await page.evaluate(() => document.documentElement.scrollWidth - document.documentElement.clientWidth)).toBe(0);
    }
    await page.getByRole("button", { name: "Stop Classify all" }).click();
    await expect(toasts(page)).toContainText("You stopped it");
    await expect(page.getByRole("button", { name: "Stop Classify all" })).toHaveCount(0);
    const stopped = model.asked().length;
    await expect(page.getByRole("button", { name: /Confirm/ }).first()).toBeVisible();

    model.delay = 0;
    await all.click();
    await expect(question).toContainText(/Roughly (less than a minute|about \d+ min), going by last time/);
    await question.getByRole("button", { name: "Classify all" }).click();
    await expect(toasts(page)).toContainText("Classify all finished", { timeout: 60_000 });
    const calls = model.asked().slice(stopped).map((call) => (JSON.parse((JSON.parse(call.body) as { messages: { content: string }[] }).messages[1]!.content) as { emails: unknown[] }).emails.length);
    expect(calls.length).toBeGreaterThan(1);
    expect(Math.max(...calls)).toBeLessThanOrEqual(5);
  });
});

test.describe("Classify on a model that can't be asked", () => {
  test.use({ signedIn: false });

  test("says so before anything starts, keeps the way to the setup in reach, and saves no pace from a stopped request", async ({ page, allowConsole }) => {
    allowConsole(/./); // the program that isn't there
    await page.goto("/signup");
    await page.getByLabel("Email").fill("no-model@example.com");
    await page.getByLabel("Password", { exact: true }).fill(PASSWORD);
    await page.getByRole("checkbox", { name: /inbox/i }).check();
    await page.getByRole("button", { name: "Create account" }).click();
    const nav = page.getByRole("navigation", { name: "Main" });
    await nav.getByRole("link", { name: "Settings" }).click();
    await test_(page);
    await card(page).getByRole("button", { name: "Use this model" }).click();
    await expect(card(page)).toContainText("is in use");
    await nav.getByRole("link", { name: "Inbox" }).click();
    const asks: string[] = [];
    page.on("request", (request) => void (request.url().endsWith("/api/classify-all") && asks.push(request.url())));
    const all = page.getByRole("button", { name: "Classify all" });
    const start = async () => {
      await all.click();
      await page.getByRole("alertdialog").getByRole("button", { name: "Classify all" }).click();
    };

    // Stopped while the first request is out: there is no pace to go by next time.
    model.delay = 4000;
    await start();
    await expect.poll(() => model.asked().length).toBe(1);
    await page.getByRole("button", { name: "Stop Classify all" }).click();
    await expect(toasts(page)).toContainText("You stopped it");
    await all.click();
    await expect(page.getByRole("alertdialog")).toContainText("shows after the first answers");
    await page.getByRole("alertdialog").getByRole("button", { name: "Cancel" }).click();

    // The program is gone: the message and the card are both there, and the card's link can be pressed.
    model.delay = 0;
    model.behaviour = "closed";
    await start();
    await expect(toasts(page)).toContainText("Classify all stopped");
    await activity(page).getByRole("link", { name: "Open the setup" }).click();
    await expect(page).toHaveURL(/\/settings/);
    await nav.getByRole("link", { name: "Inbox" }).click();

    // This browser has no model set up: said at the click, with no question and no request.
    await page.evaluate(() => window.localStorage.removeItem("winnowbox:local-ai"));
    await page.reload();
    const before = asks.length;
    await all.click();
    await expect(activity(page)).toContainText("No model is set up in this browser");
    await expect(activity(page).getByRole("link", { name: "Open the setup" })).toBeVisible();
    await expect(page.getByRole("alertdialog")).toHaveCount(0);
    expect(asks.length).toBe(before);
  });
});
