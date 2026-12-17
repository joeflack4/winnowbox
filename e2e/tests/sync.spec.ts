import { expect, test } from "../helpers/app";
import { apiChange, labelIds, openInbox, row, section } from "../helpers/ui";

const LUNCH = "Lunch on Thursday?";

test.beforeEach(async ({ page }) => {
  await openInbox(page);
});

test("Sync picks up a new email that arrived in Gmail meanwhile", async ({ page, hooks }) => {
  await expect(page.getByText("27 emails in your inbox")).toBeVisible();
  await hooks.addMessage({ thread_id: "new-mail-1", from_owner: false, subject: "Fresh from the test hook", text: "A brand new email." });
  // the page does not know yet: it shows what it last read
  await expect(row(page, "Fresh from the test hook")).toHaveCount(0);
  await page.getByRole("button", { name: "Sync" }).click();
  await expect(row(section(page, "Uncategorized"), "Fresh from the test hook")).toBeVisible();
  await expect(page.getByText("28 emails in your inbox")).toBeVisible();
});

test("Sync picks up a new reply in an existing thread", async ({ page, hooks }) => {
  await hooks.addMessage({ thread_id: "t08", from_owner: false, text: "Following up on lunch." });
  await page.getByRole("button", { name: "Sync" }).click();
  const lunch = row(section(page, "Uncategorized"), LUNCH);
  await lunch.getByRole("button", { name: LUNCH, exact: true }).click();
  await expect(lunch.getByRole("article")).toHaveCount(2);
  await expect(lunch.getByRole("article").last()).toContainText("Following up on lunch.");
});

test("a new email added with a label lands in that label's section", async ({ page, hooks }) => {
  await hooks.addMessage({ thread_id: "new-mail-2", from_owner: false, subject: "Statement", text: "Your statement.", label_names: ["receipts"] });
  await page.getByRole("button", { name: "Sync" }).click();
  await expect(row(section(page, "receipts"), "Statement")).toBeVisible();
  await expect(row(section(page, "Uncategorized"), "Statement")).toHaveCount(0);
});

test("Sync shows an email archived elsewhere as gone, and one relabeled elsewhere in its new section", async ({ page }) => {
  const ids = await labelIds(page);
  expect((await apiChange(page, "/api/threads/archive", { thread_ids: ["t08"] })).status).toBe(200);
  expect((await apiChange(page, "/api/threads/labels", { thread_ids: ["t10"], add: [ids["finance"]!], remove: [] })).status).toBe(200);
  // still the old picture until the owner syncs
  await expect(row(section(page, "Uncategorized"), LUNCH)).toBeVisible();
  await page.getByRole("button", { name: "Sync" }).click();
  await expect(row(page, LUNCH)).toHaveCount(0);
  await expect(row(section(page, "finance"), "Draft agenda")).toBeVisible();
  await expect(row(section(page, "Uncategorized"), "Draft agenda")).toHaveCount(0);
});

test("loading the page fetches the latest without pressing Sync", async ({ page, hooks }) => {
  await hooks.addMessage({ thread_id: "new-mail-3", from_owner: false, subject: "Arrived before reload", text: "Hello." });
  await openInbox(page);
  await expect(row(section(page, "Uncategorized"), "Arrived before reload")).toBeVisible();
});

test("while it syncs, Sync is off and says so; the new mail shows only when the answer is in", async ({ page, hooks, holdRequest }) => {
  await hooks.addMessage({ thread_id: "new-mail-4", from_owner: false, subject: "Held back", text: "Hello." });
  const held = await holdRequest(/\/api\/sync$/, { stage: "response" });
  await page.getByRole("button", { name: "Sync" }).click();
  await expect.poll(() => held.seen()).toBe(1);
  await expect(page.getByRole("button", { name: "Sync" })).toBeDisabled();
  await expect(page.getByRole("status").filter({ hasText: "Syncing" })).toBeVisible();
  await expect(row(page, "Held back")).toHaveCount(0);
  await held.release();
  await expect(row(section(page, "Uncategorized"), "Held back")).toBeVisible();
  await expect(page.getByRole("button", { name: "Sync" })).toBeEnabled();
});

test("Sync says when it last ran", async ({ page }) => {
  await expect(page.getByText(/emails? in your inbox · synced /)).toBeVisible();
  await page.getByRole("button", { name: "Sync" }).hover();
  await expect(page.getByRole("tooltip")).toContainText("Last synced");
});
