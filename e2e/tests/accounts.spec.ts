import AxeBuilder from "@axe-core/playwright";
import { EMAIL, expect, httpError, PASSWORD, test } from "../helpers/app";

test.describe("accounts", () => {
  test.use({ signedIn: false });

  test("signing up for Fresh Start only shows Fresh Start and Settings, on a sample mailbox", async ({ page }) => {
    await page.goto("/login?error=google");
    await expect(page.getByRole("alert")).toContainText("Signing in with Google didn't work.");
    await page.getByRole("link", { name: "Create an account" }).click();
    await expect(page).toHaveURL(/\/signup$/);
    await expect(page.getByRole("button", { name: "Create account" })).toBeVisible(); // the address changes before the page does
    await page.getByLabel("Email").fill("new@example.com");
    await page.getByLabel("Password", { exact: true }).fill(PASSWORD);
    const create = page.getByRole("button", { name: "Create account" });
    await expect(create).toBeDisabled(); // nothing chosen yet
    await expect(page.getByRole("link", { name: "Continue with Google" })).toHaveCount(0); // not switched on here
    await page.getByRole("checkbox", { name: "Fresh Start" }).check();
    const scan = await new AxeBuilder({ page }).analyze();
    expect(scan.violations.map((v) => v.id)).toEqual([]);
    await create.click();

    await expect(page).toHaveURL(/\/fresh-start$/);
    const nav = page.getByRole("navigation", { name: "Main" });
    await expect(nav.getByRole("link")).toHaveCount(2);
    await expect(page.getByRole("button", { name: "Sync" })).toHaveCount(0);
    await expect(page.getByRole("button", { name: "Classify all" })).toHaveCount(0);
    await expect(page.getByRole("status").filter({ hasText: "Sample mailbox" })).toHaveCount(1);
    await expect(page.getByRole("status").filter({ hasText: "Demo mode" })).toHaveCount(0);
    await page.goto("/"); // there is no inbox to go to
    await expect(page).toHaveURL(/\/fresh-start$/);
    await nav.getByRole("link", { name: "Settings" }).click();
    await expect(page.getByRole("heading", { level: 2, name: "AI accounts" })).toBeVisible();
    await expect(page.getByRole("button", { name: "Connect Hugging Face" })).toBeDisabled();
    await expect(page.getByRole("heading", { name: "Pipeline steps" })).toHaveCount(0); // the owner's alone
    const overflow = await page.evaluate(() => document.documentElement.scrollWidth - document.documentElement.clientWidth);
    expect(overflow).toBeLessThanOrEqual(0);
  });

  test("a person exports their data and deletes their account; the owner has no delete button", async ({ page, allowConsole }) => {
    allowConsole(httpError(403, "/api/account/delete"));
    allowConsole(httpError(401, "/api/login"));
    await page.goto("/signup");
    await page.getByLabel("Email").fill("leaving@example.com");
    await page.getByLabel("Password", { exact: true }).fill(PASSWORD);
    await page.getByRole("checkbox", { name: "Fresh Start" }).check();
    await page.getByRole("button", { name: "Create account" }).click();
    await page.getByRole("navigation", { name: "Main" }).getByRole("link", { name: "Settings" }).click();

    const download = page.waitForEvent("download");
    await page.getByRole("link", { name: "Export my data" }).click();
    expect((await download).suggestedFilename()).toBe("winnowbox-data.json");

    await page.getByRole("button", { name: "Delete my account" }).click();
    const dialog = page.getByRole("dialog", { name: "Delete your account?" });
    await expect(dialog).toContainText("It cannot be undone.");
    const scan = await new AxeBuilder({ page }).include('[role="dialog"]').analyze();
    expect(scan.violations.map((v) => v.id)).toEqual([]);
    await dialog.getByLabel("Your password", { exact: true }).fill("not-the-password");
    await dialog.getByRole("button", { name: "Delete for good" }).click();
    await expect(dialog.getByRole("alert")).toHaveText("That password isn't right.");
    await dialog.getByLabel("Your password", { exact: true }).fill(PASSWORD);
    await dialog.getByRole("button", { name: "Delete for good" }).click();

    await expect(page).toHaveURL(/\/login\?deleted=1$/);
    await expect(page.getByRole("status")).toHaveText("Your account was deleted.");
    await page.getByLabel("Email").fill("leaving@example.com");
    await page.getByLabel("Password").fill(PASSWORD);
    await page.getByRole("button", { name: "Sign in" }).click();
    await expect(page.getByRole("alert")).toHaveText("That email or password isn't right.");

    await page.getByLabel("Email").fill(EMAIL);
    await page.getByRole("button", { name: "Sign in" }).click();
    await page.getByRole("navigation", { name: "Main" }).getByRole("link", { name: "Settings" }).click();
    await expect(page.getByRole("link", { name: "Export my data" })).toBeVisible();
    await expect(page.getByRole("button", { name: "Delete my account" })).toHaveCount(0);
  });

  test("a temporary password leads to a new password page, and a wrong current password does not sign out", async ({ page, allowConsole }) => {
    allowConsole(httpError(403, "/api/account/password"));
    // The server only hands out temporary passwords from a script, so the session says so here.
    let temporary = true;
    await page.route("**/api/session", async (route) => {
      const response = await route.fetch();
      if (!temporary || !response.ok()) return route.fulfill({ response });
      const body = await response.json();
      body.user.must_change_password = true;
      return route.fulfill({ response, json: body });
    });
    await page.goto("/login");
    await page.getByLabel("Email").fill(EMAIL);
    await page.getByLabel("Password").fill(PASSWORD);
    await page.getByRole("button", { name: "Sign in" }).click();
    await expect(page).toHaveURL(/\/password$/);
    await page.goto("/settings");
    await expect(page).toHaveURL(/\/password$/);

    await page.getByLabel("Current password", { exact: true }).fill("not-the-current-password");
    await page.getByLabel("New password", { exact: true }).fill(`${PASSWORD}-new`);
    await page.getByRole("button", { name: "Save new password" }).click();
    await expect(page.getByRole("alert")).toHaveText("Your current password isn't right.");
    await expect(page).toHaveURL(/\/password$/);

    await page.getByLabel("Current password", { exact: true }).fill(PASSWORD);
    temporary = false;
    await page.getByRole("button", { name: "Save new password" }).click();
    await expect(page).toHaveURL(/\/$/);
    await expect(page.getByRole("navigation", { name: "Main" })).toBeVisible();
    // The hooks' reset keeps the owner's password, so put it back.
    const session = await (await page.request.get("/api/session")).json();
    const back = await page.request.post("/api/account/password", {
      data: { current_password: `${PASSWORD}-new`, new_password: PASSWORD },
      headers: { Origin: new URL(page.url()).origin, "X-CSRF-Token": session.csrf_token },
    });
    expect(back.status()).toBe(204);
  });
});
