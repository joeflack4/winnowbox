import { expect, test } from "../helpers/app";

test("the plans can be read, and none can be bought while payment is off", async ({ page }) => {
  await page.goto("/plans");
  await expect(page.getByRole("heading", { level: 1, name: "Plans" })).toBeVisible();
  await expect(page.getByText("Payments aren’t open yet.")).toBeVisible();
  await expect(page.getByRole("heading", { level: 2 })).toHaveText(["Free", "Plus", "Pro"]);
  for (const button of await page.getByRole("button", { name: "Not open yet" }).all()) await expect(button).toBeDisabled();
  await expect(page.getByText("Your plan")).toHaveCount(1);
  await expect(page.getByText(/prices are examples/)).toBeVisible();
  const wide = await page.evaluate(() => document.documentElement.scrollWidth > document.documentElement.clientWidth);
  expect(wide).toBe(false);
});
