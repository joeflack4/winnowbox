import { expect, test } from "../helpers/app";
import { openInbox, row, section } from "../helpers/ui";

const SUBJECT = "Schedule change";
const ANDROID_UA =
  "Mozilla/5.0 (Linux; Android 14; Pixel 8) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/126.0.0.0 Mobile Safari/537.36";

test.use({ userAgent: ANDROID_UA });

test.beforeEach(async ({ page }) => {
  await openInbox(page);
});

// Taps by position, not by the button's name: the whole text area of a row opens the email.
for (const where of ["the subject", "the sender", "the date", "empty space to the right"] as const) {
  test(`tapping ${where} opens the email in place and a second tap closes it`, async ({ page, isMobile }) => {
    test.skip(!isMobile, "touch taps need the phone profile");
    const li = row(section(page, "Uncategorized"), SUBJECT);
    const opener = li.getByRole("button", { name: SUBJECT, exact: true });
    await expect(opener).toHaveAttribute("aria-expanded", "false");
    const area = li.locator("div.group").first(); // the text area the button covers
    await area.scrollIntoViewIfNeeded();
    expect((await area.boundingBox())!.height).toBeGreaterThanOrEqual(44);
    // Where to tap, measured fresh each time: opening scrolls the row to the top of the screen.
    const pointOf = async () => {
      const areaBox = (await area.boundingBox())!;
      const target =
        where === "the subject"
          ? opener
          : where === "the sender"
            ? li.getByText("You, Ben", { exact: true })
            : where === "the date"
              ? li.locator("time").first()
              : null;
      const box = target ? (await target.boundingBox())! : { x: areaBox.x + areaBox.width - 12, y: areaBox.y, width: 1, height: areaBox.height };
      return { x: box.x + box.width / 2, y: box.y + box.height / 2 };
    };
    let point = await pointOf();
    await page.touchscreen.tap(point.x, point.y);
    await expect(opener).toHaveAttribute("aria-expanded", "true");
    const panel = li.getByRole("region", { name: new RegExp(`^Thread: ${SUBJECT}`) });
    await expect(panel.getByRole("list", { name: "Messages, oldest first" })).toBeVisible();
    // the first message is in view, and a plain open does not put the cursor in the reply box
    await expect(panel.getByRole("article").first()).toBeInViewport();
    await expect(panel.locator(":focus")).toHaveCount(0);
    point = await pointOf();
    await page.touchscreen.tap(point.x, point.y);
    await expect(opener).toHaveAttribute("aria-expanded", "false");
    await expect(panel).toHaveCount(0);
  });
}

test("an open email stays open when a sync finishes while it loads and after it", async ({ page, isMobile }) => {
  test.skip(!isMobile, "touch taps need the phone profile");
  const li = row(section(page, "Uncategorized"), SUBJECT);
  const opener = li.getByRole("button", { name: SUBJECT, exact: true });
  await li.locator("time").first().scrollIntoViewIfNeeded();
  const date = (await li.locator("time").first().boundingBox())!;
  await page.touchscreen.tap(date.x + date.width / 2, date.y + date.height / 2);
  await page.getByRole("button", { name: "Sync" }).click();
  await expect(page.getByRole("button", { name: "Sync" })).toBeEnabled();
  await page.evaluate(() => window.dispatchEvent(new Event("focus")));
  await expect(opener).toHaveAttribute("aria-expanded", "true");
  await expect(li.getByRole("list", { name: "Messages, oldest first" })).toBeVisible();
});

test("selecting text in a row does not toggle it", async ({ page, isMobile }) => {
  test.skip(isMobile === true, "mouse selection");
  const li = row(section(page, "Uncategorized"), SUBJECT);
  const opener = li.getByRole("button", { name: SUBJECT, exact: true });
  const text = (await li.getByText("You, Ben", { exact: true }).boundingBox())!;
  await page.mouse.move(text.x + 1, text.y + text.height / 2);
  await page.mouse.down();
  await page.mouse.move(text.x + text.width - 1, text.y + text.height / 2, { steps: 5 });
  await page.mouse.up();
  await expect(opener).toHaveAttribute("aria-expanded", "false"); // a drag is not a tap
});
