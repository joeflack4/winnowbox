import { expect, test } from "../helpers/app";
import { buttonNames, openInbox, openThread, row, rowButton, section, toasts } from "../helpers/ui";

const LUNCH = "Lunch on Thursday?";
const HIERARCHY = "- Lunch on Thursday\n  - Question: is the owner free?"; // what the demo Claude answers

// Reading the clipboard back is the only way to know the text really is there.
test.use({ permissions: ["clipboard-read", "clipboard-write"] });

const SLOW = { timeout: 20_000 };
const clipboard = (page: import("@playwright/test").Page) => page.evaluate(() => navigator.clipboard.readText());

async function onlyRun(hooks: import("../helpers/app").Hooks, page: import("@playwright/test").Page) {
  await expect.poll(async () => (await hooks.activeRuns(page.context().request)).length).toBe(1);
  return (await hooks.activeRuns(page.context().request))[0]!;
}

test("run, then the reply appears, the button becomes Copy, and Copy puts the text on the clipboard", async ({ page, hooks }) => {
  await hooks.freezeClock();
  await openInbox(page);
  const lunch = row(section(page, "Uncategorized"), LUNCH);
  expect(await buttonNames(lunch)).toContain("Organize hierarchy");

  await rowButton(lunch, "Organize hierarchy").click();
  await expect(toasts(page)).toContainText("Organize hierarchy started");
  await expect(lunch.getByRole("button", { name: "Working: show run details" })).toBeVisible();
  await expect(rowButton(lunch, "Copy hierarchy")).toHaveCount(0); // not before Claude has answered

  await hooks.completeRun((await onlyRun(hooks, page)).id);
  await expect(rowButton(lunch, "Copy hierarchy")).toBeVisible(SLOW);
  await expect(rowButton(lunch, "Organize hierarchy")).toHaveCount(0);

  // the reply is in the thread: the last message, from the owner to the owner's own address only
  const panel = await openThread(page, lunch, LUNCH);
  const last = panel.getByRole("article").last();
  await expect(panel.getByRole("article")).toHaveCount(2);
  await expect(last).toContainText("You");
  await expect(last).toContainText("to demo.owner@example.com");
  await expect(last).toContainText("Organized hierarchy:");
  await expect(last).toContainText("Lunch on Thursday");

  await rowButton(lunch, "Copy hierarchy").click();
  await expect(toasts(page)).toContainText("Copied to clipboard");
  expect(await clipboard(page)).toBe(HIERARCHY);
});

test("a newer reply in the thread puts the button back to Organize hierarchy", async ({ page, hooks }) => {
  await openInbox(page);
  const notes = row(section(page, "finance"), "Meeting notes"); // an organized reply, then a newer message from Cara
  await expect(rowButton(notes, "Organize hierarchy")).toBeVisible();
  await expect(rowButton(notes, "Copy hierarchy")).toHaveCount(0);

  const budget = row(section(page, "finance"), "Budget notes"); // the organized reply is the last message
  await expect(rowButton(budget, "Copy hierarchy")).toBeVisible();
  await hooks.addMessage({ thread_id: "t16", from_owner: false, text: "Can you add the insurance line too?" });
  await page.getByRole("button", { name: "Sync" }).click();
  await expect(rowButton(budget, "Organize hierarchy")).toBeVisible();
  await expect(rowButton(budget, "Copy hierarchy")).toHaveCount(0);
});

test("a reply from the owner after the hierarchy also resets it (only the marker line at the top counts)", async ({ page, hooks }) => {
  await openInbox(page);
  const budget = row(section(page, "finance"), "Budget notes");
  await expect(rowButton(budget, "Copy hierarchy")).toBeVisible();
  await hooks.addMessage({ thread_id: "t16", from_owner: true, text: "Looks right to me." });
  await page.getByRole("button", { name: "Sync" }).click();
  await expect(rowButton(budget, "Organize hierarchy")).toBeVisible();
});

test("an organized thread from before the page loaded is ready to copy at once, with its exact text", async ({ page }) => {
  await openInbox(page);
  const budget = row(section(page, "finance"), "Budget notes");
  await rowButton(budget, "Copy hierarchy").click();
  await expect(toasts(page)).toContainText("Copied to clipboard");
  expect(await clipboard(page)).toBe("- Budget\n  - Rent: 1200\n  - Food: 400\n  - Travel: 250\n  - Misc: 90");
});

test("Copy stays after a reload, because it is read from the thread, not remembered", async ({ page, hooks }) => {
  await hooks.freezeClock();
  await openInbox(page);
  await rowButton(row(section(page, "Uncategorized"), LUNCH), "Organize hierarchy").click();
  await hooks.completeRun((await onlyRun(hooks, page)).id);
  await expect(rowButton(row(section(page, "Uncategorized"), LUNCH), "Copy hierarchy")).toBeVisible(SLOW);
  await openInbox(page);
  await expect(rowButton(row(section(page, "Uncategorized"), LUNCH), "Copy hierarchy")).toBeVisible();
});

test("a second organize after a newer reply makes a second reply, and Copy has the new text", async ({ page, hooks }) => {
  await hooks.freezeClock();
  await openInbox(page);
  const lunch = row(section(page, "Uncategorized"), LUNCH);
  await rowButton(lunch, "Organize hierarchy").click();
  await hooks.completeRun((await onlyRun(hooks, page)).id);
  await expect(rowButton(lunch, "Copy hierarchy")).toBeVisible(SLOW);

  await hooks.addMessage({ thread_id: "t08", from_owner: false, text: "One more thing to add." });
  await page.getByRole("button", { name: "Sync" }).click();
  await expect(rowButton(lunch, "Organize hierarchy")).toBeVisible();
  await rowButton(lunch, "Organize hierarchy").click();
  await expect.poll(async () => (await hooks.activeRuns(page.context().request)).length).toBe(1);
  const [second] = await hooks.activeRuns(page.context().request);
  await hooks.completeRun(second!.id, { result: { output_text: "- Plans\n  - Thursday lunch" } });
  await expect(rowButton(lunch, "Copy hierarchy")).toBeVisible(SLOW);
  await rowButton(lunch, "Copy hierarchy").click();
  expect(await clipboard(page)).toBe("- Plans\n  - Thursday lunch");
});

test("a double click on Organize hierarchy starts one run", async ({ page, hooks }) => {
  await hooks.freezeClock();
  await openInbox(page);
  const posts: string[] = [];
  page.on("request", (r) => {
    if (r.method() === "POST" && /\/api\/actions\/[^/]+\/run$/.test(r.url())) posts.push(r.url());
  });
  await rowButton(row(section(page, "Uncategorized"), LUNCH), "Organize hierarchy").dblclick();
  await expect(toasts(page)).toContainText("Organize hierarchy started");
  await onlyRun(hooks, page);
  expect(posts).toHaveLength(1);
});

test("the demo Claude finishes on its own after a few seconds", async ({ page }) => {
  test.slow();
  await openInbox(page);
  const parking = row(section(page, "Uncategorized"), "Parking permit");
  await rowButton(parking, "Organize hierarchy").click();
  await expect(rowButton(parking, "Copy hierarchy")).toBeVisible({ timeout: 30_000 });
  await expect(toasts(page)).toContainText("Organize hierarchy finished");
});

test("Claude's failure leaves the email as it was and says so", async ({ page, hooks }) => {
  await hooks.freezeClock();
  await openInbox(page);
  const lunch = row(section(page, "Uncategorized"), LUNCH);
  await rowButton(lunch, "Organize hierarchy").click();
  await hooks.completeRun((await onlyRun(hooks, page)).id, { status: "failed" });
  await expect(toasts(page)).toContainText("Organize hierarchy failed", SLOW);
  await expect(rowButton(lunch, "Organize hierarchy")).toBeVisible();
  await expect(rowButton(lunch, "Copy hierarchy")).toHaveCount(0);
  const panel = await openThread(page, lunch, LUNCH);
  await expect(panel.getByRole("article")).toHaveCount(1); // no reply was sent
});
