// Not part of `npm test`. `E2E_SCREENSHOTS_DIR=/some/folder npm run screenshots` saves a picture of each page, at desktop
// and phone size, of the made-up demo mailbox, for a visual review.
import { mkdirSync } from "node:fs";
import { join } from "node:path";
import { expect, test } from "../helpers/app";
import { openInbox, openPage, openRowMenu, openThread, row, rowButton, section } from "../helpers/ui";

const dir = process.env.E2E_SCREENSHOTS_DIR ?? "";

function shot(name: string, page: import("@playwright/test").Page, project: string, fullPage = true) {
  mkdirSync(dir, { recursive: true });
  return page.screenshot({ path: join(dir, `${name}-${project === "phone-390" ? "phone" : "desktop"}.png`), fullPage });
}

test.describe("@screenshots signed out", () => {
  test.use({ signedIn: false });
  test("login", async ({ page }, info) => {
    await page.goto("/login");
    await expect(page.getByRole("heading", { level: 1, name: "Winnowbox" })).toBeVisible();
    await shot("01-login", page, info.project.name);
  });
});

test("@screenshots inbox", async ({ page }, info) => {
  await openInbox(page);
  await shot("02-inbox", page, info.project.name);
  await shot("02-inbox-first-screen", page, info.project.name, false);
});

test("@screenshots open thread", async ({ page }, info) => {
  await openInbox(page);
  const panel = await openThread(page, row(section(page, "finance"), "Meeting notes"), "Meeting notes");
  await panel.getByRole("region", { name: "Reply" }).getByRole("textbox", { name: "Message" }).fill("Thanks, adding it to the notes.");
  await panel.scrollIntoViewIfNeeded();
  await shot("03-open-thread", page, info.project.name, false);
});

test("@screenshots bulk bar", async ({ page }, info) => {
  await openInbox(page);
  await row(section(page, "Uncategorized"), "Lunch on Thursday?").getByRole("checkbox").check();
  await row(section(page, "Uncategorized"), "Parking permit").getByRole("checkbox").check();
  await expect(page.getByRole("region", { name: "Bulk actions" })).toContainText("2 selected");
  await shot("04-bulk-bar", page, info.project.name, false);
});

test("@screenshots job panel", async ({ page }, info) => {
  await openInbox(page);
  await rowButton(row(section(page, "job-hunt"), "More matches for you"), "Apply to jobs").click();
  await expect(page.getByRole("dialog", { name: "Apply to jobs" })).toBeVisible();
  await shot("05-job-panel", page, info.project.name, false);
});

test("@screenshots actions", async ({ page }, info) => {
  await openPage(page, "Actions");
  await shot("06-actions", page, info.project.name);
  await page.getByRole("button", { name: "New action" }).click();
  await expect(page.getByRole("dialog", { name: "New action" })).toBeVisible();
  await shot("06-actions-new-form", page, info.project.name, false);
});

test("@screenshots settings", async ({ page }, info) => {
  await openPage(page, "Settings");
  await shot("07-settings", page, info.project.name);
});

test("@screenshots classification", async ({ page }, info) => {
  await openPage(page, "Classification");
  await page.getByRole("group", { name: "news" }).getByRole("textbox", { name: "Description" }).fill("Digests and headlines I read later.");
  await shot("08-classification", page, info.project.name);
});

test("@screenshots label menu", async ({ page }, info) => {
  await openInbox(page);
  const contract = row(section(page, "Uncategorized"), "Contract needs your signature");
  await contract.getByRole("button", { name: "Label", exact: true }).click();
  await expect(page.getByRole("group", { name: /^Labels for Contract/ })).toBeVisible();
  await shot("09-label-menu", page, info.project.name, false);
});

test("@screenshots ellipsis menu", async ({ page }, info) => {
  await openInbox(page);
  await openRowMenu(page, row(section(page, "Uncategorized"), "Lunch on Thursday?"));
  await shot("10-ellipsis-menu", page, info.project.name, false);
});

test("@screenshots move to group menu", async ({ page }, info) => {
  await openInbox(page);
  await row(section(page, "news"), "Weekly roundup: ten links worth your time").getByRole("button", { name: "Move to group" }).click();
  await expect(page.getByRole("menu")).toBeVisible();
  await shot("11-move-menu", page, info.project.name, false);
});

test("@screenshots bulk label menu", async ({ page }, info) => {
  await openInbox(page);
  await row(section(page, "Uncategorized"), "Contract needs your signature").getByRole("checkbox").check();
  await row(section(page, "Uncategorized"), "Lunch on Thursday?").getByRole("checkbox").check();
  await page.getByRole("region", { name: "Bulk actions" }).getByRole("button", { name: "Label" }).click();
  await expect(page.getByRole("group", { name: /^Labels for 2 emails/ })).toBeVisible();
  await shot("12-bulk-label-menu", page, info.project.name, false);
});

test("@screenshots cut-down rows (3 buttons) and settings stepper", async ({ page }, info) => {
  await openPage(page, "Settings");
  await page.getByRole("group", { name: "Buttons on each row" }).getByRole("button", { name: "Fewer buttons" }).click();
  await page.getByRole("group", { name: "Buttons on each row" }).getByRole("button", { name: "Fewer buttons" }).click();
  await expect(page.getByRole("group", { name: "Buttons on each row" }).locator("output")).toHaveText("3");
  await shot("13-settings-three-buttons", page, info.project.name, false);
  await page.getByRole("navigation", { name: "Main" }).getByRole("link", { name: "Inbox" }).click();
  await expect(page.getByRole("heading", { level: 2, name: /^Uncategorized/ })).toBeVisible();
  await shot("14-inbox-three-buttons", page, info.project.name, false);
});
