import { expect, test } from "../helpers/app";
import { openInbox, openThread, row, section } from "../helpers/ui";

const LUNCH = "Lunch on Thursday?";
const PARKING = "Parking permit";

test.beforeEach(async ({ page }) => {
  await openInbox(page);
});

test("on a wide screen the bar sits directly under the navbar, stays there while scrolling, and the list does not jump", async ({ page }, testInfo) => {
  test.skip(testInfo.project.name === "phone-390", "wide screens only");
  const lunch = row(section(page, "Uncategorized"), LUNCH);
  const before = (await lunch.boundingBox())!;
  const firstSection = (await section(page, "Uncategorized").boundingBox())!;
  await lunch.getByRole("checkbox").check();
  const bar = page.getByRole("region", { name: "Bulk actions" });
  await expect(bar).toBeVisible();
  const header = (await page.getByRole("banner").boundingBox())!;
  const box = (await bar.boundingBox())!;
  expect(box.y).toBeGreaterThanOrEqual(header.y + header.height - 1); // never over the navbar
  // the list did not jump when the bar appeared, and the ticked row is not covered by it
  const after = (await lunch.boundingBox())!;
  expect(Math.abs(after.y - before.y)).toBeLessThanOrEqual(1);
  expect(Math.abs((await section(page, "Uncategorized").boundingBox())!.y - firstSection.y)).toBeLessThanOrEqual(1);
  expect(after.y).toBeGreaterThanOrEqual(box.y + box.height);
  // it stays put while the inbox scrolls
  await page.mouse.wheel(0, 1200);
  // stuck: directly under the navbar
  await expect.poll(async () => Math.round((await bar.boundingBox())!.y) - Math.round(header.y + header.height)).toBeLessThanOrEqual(8); // directly under the navbar (the bar is centred in a strip a few pixels taller)
  // and it goes away again without a jump
  await page.mouse.wheel(0, -2000);
  await lunch.getByRole("checkbox").uncheck();
  await expect(bar).toHaveCount(0);
  expect(Math.abs((await lunch.boundingBox())!.y - before.y)).toBeLessThanOrEqual(1);
});

test("on a wide screen an opened email scrolls clear of the navbar and the bar", async ({ page }, testInfo) => {
  test.skip(testInfo.project.name === "phone-390", "wide screens only");
  await row(section(page, "Uncategorized"), PARKING).getByRole("checkbox").check();
  const bar = page.getByRole("region", { name: "Bulk actions" });
  const lunch = row(section(page, "Uncategorized"), LUNCH);
  await openThread(page, lunch, LUNCH);
  const barBox = (await bar.boundingBox())!;
  const lunchBox = (await lunch.boundingBox())!;
  expect(lunchBox.y).toBeGreaterThanOrEqual(barBox.y + barBox.height - 1);
});

test("on a phone the bar stays at the bottom, as before", async ({ page }, testInfo) => {
  test.skip(testInfo.project.name !== "phone-390", "phones only");
  await row(section(page, "Uncategorized"), LUNCH).getByRole("checkbox").check();
  const bar = page.getByRole("region", { name: "Bulk actions" });
  await expect(bar).toBeVisible();
  await page.mouse.wheel(0, 1500);
  await expect(bar).toBeInViewport({ ratio: 1 });
  const box = (await bar.boundingBox())!;
  expect(box.y + box.height).toBeGreaterThan(page.viewportSize()!.height - 40);
  const header = (await page.getByRole("banner").boundingBox())!;
  expect(box.y).toBeGreaterThan(header.y + header.height + 100);
});
