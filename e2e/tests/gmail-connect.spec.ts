import AxeBuilder from "@axe-core/playwright";
import type { Page } from "@playwright/test";
import { expect, GOOGLE_URL, httpError, PASSWORD, test } from "../helpers/app";

const ROBIN = "robin.tester@example.com";
const ROBINS_MAIL = "Robin: kayak club meets on Saturday";

async function signUp(page: Page, email: string): Promise<void> {
  await page.goto("/signup");
  await page.getByLabel("Email").fill(email);
  await page.getByLabel("Password", { exact: true }).fill(PASSWORD);
  await page.getByRole("checkbox", { name: "Everyday inbox" }).check();
  await page.getByRole("button", { name: "Create account" }).click();
  await expect(page.getByRole("navigation", { name: "Main" })).toBeVisible();
}

const nav = (page: Page, name: string) => page.getByRole("navigation", { name: "Main" }).getByRole("link", { name }).click();

/** From the Gmail card to Google's account picker. */
async function toGoogle(page: Page, button = "Connect Gmail"): Promise<void> {
  await nav(page, "Settings");
  await page.getByRole("region", { name: "Gmail", exact: true }).getByRole("button", { name: button }).click();
  await expect(page.getByText("Stand-in for Google (test)")).toBeVisible();
}

async function allow(page: Page, account: string): Promise<void> {
  await page.getByRole("button", { name: account }).click();
  await page.getByRole("button", { name: "Continue" }).click(); // the unverified-app warning
  await page.getByRole("button", { name: "Continue" }).click(); // the permission
}

const noOverflow = async (page: Page) =>
  expect(await page.evaluate(() => document.documentElement.scrollWidth - document.documentElement.clientWidth)).toBeLessThanOrEqual(0);

test.describe("connect your own Gmail", () => {
  test.use({ signedIn: false, otherOrigins: [GOOGLE_URL] });
  test.beforeEach(async ({ request, allowConsole }) => {
    expect((await request.post(`${GOOGLE_URL}/test/reset`)).status()).toBe(204);
    allowConsole(httpError(401, "/api/session"));
  });

  test("a person connects their Gmail, loses access, reconnects and disconnects", async ({ page, browser, baseURL, allowConsole }) => {
    test.slow();
    // A mailbox the server has no copy of yet answers 409 `mail_not_loaded`, and the page syncs: not a fault.
    allowConsole(httpError(409, "/api/inbox"));
    allowConsole(httpError(409, "/api/sync"));
    await signUp(page, "robin@example.com");
    await nav(page, "Inbox");
    await expect(page.getByRole("status").filter({ hasText: "Sample mailbox" })).toBeVisible();
    const sample = (await page.getByRole("checkbox", { name: /^Select / }).first().getAttribute("aria-label"))!;

    await toGoogle(page);
    await allow(page, ROBIN);
    await expect(page).toHaveURL(`${baseURL}/`);
    await expect(page.getByRole("checkbox", { name: `Select ${ROBINS_MAIL}` })).toBeVisible();
    await expect(page.getByRole("checkbox", { name: sample, exact: true })).toHaveCount(0);
    await expect(page.getByText("Sample mailbox:")).toHaveCount(0);
    await expect(page.getByText("AI features are off for connected Gmail.")).toBeVisible();
    await expect(page.getByRole("button", { name: "Classify all" })).toHaveAttribute("aria-disabled", "true");

    await nav(page, "Settings");
    const card = page.getByRole("region", { name: "Gmail", exact: true });
    await expect(card).toContainText(`Connected: ${ROBIN}, since`);
    await noOverflow(page);
    expect((await new AxeBuilder({ page }).analyze()).violations.map((v) => v.id)).toEqual([]);

    // Somebody else cannot have the same Gmail, and sees none of its mail.
    const context = await browser.newContext({ baseURL });
    const other = await context.newPage();
    await signUp(other, "second@example.com");
    await toGoogle(other);
    await allow(other, ROBIN);
    await expect(other.getByRole("alert")).toContainText("already connected to another Winnowbox account");
    await expect(other).toHaveURL(`${baseURL}/gmail/callback`); // the code and state are gone from the address
    await other.getByRole("link", { name: "Back to Settings" }).click();
    await nav(other, "Inbox");
    await expect(other.getByRole("checkbox", { name: sample, exact: true }).first()).toBeVisible();
    await expect(other.getByRole("checkbox", { name: `Select ${ROBINS_MAIL}` })).toHaveCount(0);
    await context.close();

    // Access is taken away at Google: the app says so, and reconnecting brings the mail back.
    allowConsole(httpError(409, "/api/sync"));
    allowConsole(httpError(409, "/api/inbox"));
    allowConsole(httpError(409, "/api/labels"));
    await page.goto(`${GOOGLE_URL}/connections`);
    await page.getByRole("region", { name: ROBIN }).getByRole("button", { name: "Remove access" }).click();
    await page.goto("/");
    await page.getByRole("button", { name: "Sync" }).click();
    await expect(page.getByRole("alert").filter({ hasText: "Reconnect it in Settings" })).toBeVisible();
    await toGoogle(page, "Reconnect");
    await allow(page, ROBIN);
    await expect(page.getByRole("checkbox", { name: `Select ${ROBINS_MAIL}` })).toBeVisible();

    await nav(page, "Settings");
    await card.getByRole("button", { name: "Disconnect" }).click();
    await page.getByRole("alertdialog", { name: "Disconnect Gmail?" }).getByRole("button", { name: "Disconnect" }).click();
    await expect(card.getByRole("button", { name: "Connect Gmail" })).toBeVisible();
    await nav(page, "Inbox");
    await expect(page.getByRole("checkbox", { name: sample, exact: true }).first()).toBeVisible();
    await expect(page.getByRole("checkbox", { name: `Select ${ROBINS_MAIL}` })).toHaveCount(0);
    await page.goto(`${GOOGLE_URL}/connections`);
    await expect(page.getByRole("region", { name: ROBIN })).toContainText("Winnowbox has no access");
  });

  test("saying no at Google leaves Gmail unconnected and says so", async ({ page, allowConsole }) => {
    allowConsole(httpError(400, "/api/gmail/connection/finish"));
    await signUp(page, "careful@example.com");
    await toGoogle(page);
    await page.getByRole("button", { name: "Cancel" }).click();
    await expect(page.getByRole("alert")).toContainText("You didn't allow Winnowbox at Google");
    await expect(page.getByRole("button", { name: "Try again" })).toBeVisible();
    await noOverflow(page);
    await page.getByRole("link", { name: "Back to Settings" }).click();
    await expect(page.getByRole("button", { name: "Connect Gmail" })).toBeVisible();
  });
});
