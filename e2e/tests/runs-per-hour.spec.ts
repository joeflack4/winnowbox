import { expect, test } from "../helpers/app";
import { openInbox, openPage } from "../helpers/ui";

test.describe("Claude runs per hour", () => {
  test("Settings shows 600, saves a new cap that the server keeps, and refuses a number outside 1 to 10000", async ({ page }) => {
    await openInbox(page);
    await openPage(page, "Settings");
    const field = page.getByRole("textbox", { name: "Runs per hour" });
    const card = page.getByRole("region", { name: "Claude runs per hour" });
    await expect(page.getByText("How many AI skill runs Winnowbox may start per hour; runs over the limit stay queued until there is room.")).toBeVisible();
    await expect(field).toHaveValue("600");
    await field.fill("20000");
    await expect(card.getByRole("button", { name: "Save", exact: true })).toBeDisabled();
    await field.fill("250");
    // Save is disabled while it saves too, so the answer itself is waited for.
    const saved = page.waitForResponse((r) => r.url().endsWith("/api/settings") && r.request().method() === "PATCH");
    await card.getByRole("button", { name: "Save", exact: true }).click();
    expect((await saved).ok()).toBe(true);
    await expect(card.getByRole("button", { name: "Save", exact: true })).toBeDisabled(); // saved, nothing left to save
    expect((await (await page.request.get("/api/settings")).json()).runner_max_fires_per_hour).toBe(250);
    await page.reload();
    await expect(page.getByRole("textbox", { name: "Runs per hour" })).toHaveValue("250");
  });
});
