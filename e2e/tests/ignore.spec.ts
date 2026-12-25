// Ignoring emails, as the owner does it: tick, Ignore, find them in the closed Ignored section, and take one back.
import { expect, test } from "../helpers/app";
import { checkbox, openInbox, row, rowButton, section, serverInbox, toasts } from "../helpers/ui";

const LUNCH = "Lunch on Thursday?";
const PARKING = "Parking permit";

test("ignore two emails, Classify all leaves them, stop ignoring one", async ({ page }) => {
  await openInbox(page);
  await expect(section(page, "Ignored")).toHaveCount(0);
  for (const subject of [LUNCH, PARKING]) await checkbox(row(section(page, "Uncategorized"), subject)).check();
  await page.getByRole("region", { name: "Bulk actions" }).getByRole("button", { name: "Ignore", exact: true }).click();
  await expect(toasts(page)).toContainText("Ignored 2 emails");
  await expect(row(section(page, "Uncategorized"), LUNCH)).toHaveCount(0);

  const header = section(page, "Ignored").getByRole("button", { name: /^Ignored/ });
  await expect(header).toHaveAttribute("aria-expanded", "false");
  await expect(row(page, LUNCH)).toHaveCount(0);

  // It is a Gmail label, so it is still so after a reload, which syncs again.
  await openInbox(page);
  await header.click();
  await expect(section(page, "Ignored")).toContainText("Classify all skips them.");
  await expect(row(section(page, "Ignored"), PARKING)).toBeVisible();

  const started = page.waitForResponse((r) => r.url().endsWith("/api/classify-all"));
  await page.getByRole("button", { name: "Classify all" }).click();
  const { runs } = (await (await started).json()) as { runs: { thread_ids: string[] }[] };
  const { threads } = await serverInbox(page.request);
  const sent = runs.flatMap((run) => run.thread_ids).map((id) => threads[id]?.subject);
  expect(sent.length).toBeGreaterThan(0);
  expect(sent).not.toContain(LUNCH);
  expect(sent).not.toContain(PARKING);

  await rowButton(row(section(page, "Ignored"), LUNCH), "Stop ignoring").click();
  await expect(row(section(page, "Ignored"), LUNCH)).toHaveCount(0);
  await expect(row(page, LUNCH)).toBeVisible();

  await checkbox(row(section(page, "Ignored"), PARKING)).check();
  await page.getByRole("region", { name: "Bulk actions" }).getByRole("button", { name: "Stop ignoring" }).click();
  await expect(section(page, "Ignored")).toHaveCount(0);
});
