import { expect, test } from "../helpers/app";
import { openInbox, openPage, openRowMenu, row, toasts } from "../helpers/ui";

const LUNCH = "Lunch on Thursday?";
const MEETUP = "Event invitation and hiring news";

test("two skills are added from the gallery and run the same way, and their answers show under Runs", async ({ page }) => {
  await openInbox(page);
  await openPage(page, "Actions");
  await page.getByRole("link", { name: "Skill gallery: add a ready-made one" }).click();
  for (const name of ["What needs me", "Find dates"]) {
    const card = page.getByRole("listitem", { name });
    await expect(card).toContainText("It can't send, delete, archive or label.");
    await card.getByRole("button", { name: "Add as a button" }).click();
    await expect(card.getByText("Added")).toBeVisible();
  }

  await openPage(page, "Inbox");
  for (const [subject, name] of [[LUNCH, "What needs me"], [MEETUP, "Find dates"]] as const) {
    const menu = await openRowMenu(page, row(page, subject).first());
    await menu.getByRole("menuitem", { name }).click();
    await expect(toasts(page).filter({ hasText: `${name} started` })).toContainText("Example answer. No AI read these emails.");
  }
  await openPage(page, "Runs");
  const runs = page.getByRole("list", { name: "Runs" }).locator(":scope > li");
  await expect(runs.filter({ hasText: "Succeeded" })).toHaveCount(2, { timeout: 20_000 });

  await runs.filter({ hasText: "What needs me" }).getByRole("button", { expanded: false }).click();
  await expect(page.getByTestId("skill-answer")).toContainText("Reply to Ben about lunch.");
  await expect(page.getByTestId("skill-answer")).toContainText("Example answer. No AI read these emails.");
  await runs.filter({ hasText: "Find dates" }).getByRole("button", { expanded: false }).click();
  const download = page.waitForEvent("download");
  await page.getByRole("button", { name: "Calendar file" }).click();
  expect((await download).suggestedFilename()).toBe("2027-01-14.ics");
});
