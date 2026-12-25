// The Android app's Back button runs apps/mobile/www/back.js inside this web app. It reads the page's markup, so
// this is what keeps the two in step.
import { readFileSync } from "node:fs";
import { expect, test } from "../helpers/app";
import { openInbox, row } from "../helpers/ui";

const back = readFileSync(new URL("../../apps/mobile/www/back.js", import.meta.url), "utf8");

test("the phone app's Back button closes a menu, then the open email, then says there is nothing to close", async ({ page }) => {
  await openInbox(page);
  const press = () => page.evaluate<boolean>(back);
  const subject = row(page, "Lunch on Thursday?").getByRole("button", { name: "Lunch on Thursday?" });
  await subject.click();
  await expect(subject).toHaveAttribute("aria-expanded", "true");
  await row(page, "Lunch on Thursday?").getByRole("button", { name: /^More/ }).click();
  await expect(page.getByRole("menu")).toBeVisible();

  expect(await press()).toBe(true);
  await expect(page.getByRole("menu")).toBeHidden();
  await expect(subject).toHaveAttribute("aria-expanded", "true");

  expect(await press()).toBe(true);
  await expect(subject).toHaveAttribute("aria-expanded", "false");

  expect(await press()).toBe(false);
});
