import { expect, test } from "../helpers/app";
import { openInbox, openPage, openRowMenu, row } from "../helpers/ui";

const LUNCH = "Lunch on Thursday?";
const NOT_KEPT = "Winnowbox doesn't save this answer.";

test("a skill from the gallery answers at once, the answer is not kept, and it can be run again", async ({ page }) => {
  await openInbox(page);
  await openPage(page, "Actions");
  await page.getByRole("link", { name: "Skill gallery: add a ready-made one" }).click();
  const card = page.getByRole("listitem", { name: "Draft a reply" });
  await expect(card).toContainText("It can't send, delete, archive or label.");
  await card.getByRole("button", { name: "Add as a button" }).click();
  await expect(card.getByText("Added")).toBeVisible();

  await openPage(page, "Inbox");
  const menu = await openRowMenu(page, row(page, LUNCH).first());
  await menu.getByRole("menuitem", { name: "Draft a reply" }).click();
  const answer = page.getByRole("dialog").getByTestId("skill-answer");
  await expect(answer).toContainText("Are you free for lunch on Thursday?");
  await expect(page.getByRole("dialog")).toContainText(NOT_KEPT);

  await page.reload(); // the answer was only in the page
  await openPage(page, "Runs");
  const run = page.getByRole("list", { name: "Runs" }).locator(":scope > li").filter({ hasText: "Draft a reply" });
  await run.getByRole("button", { expanded: false }).click();
  await expect(run).toContainText("The answer isn't here any more");
  await expect(run).toContainText(LUNCH);
  await run.getByRole("button", { name: "Run again" }).click();
  await page.getByRole("dialog").getByRole("button", { name: "Close" }).click();
  await expect(page.getByRole("list", { name: "Runs" }).locator(":scope > li")).toHaveCount(2);
});
