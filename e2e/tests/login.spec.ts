import { EMAIL, expect, httpError, PASSWORD, test } from "../helpers/app";
import { openInbox } from "../helpers/ui";

test.describe("login", () => {
  test.use({ signedIn: false });

  test("a visitor who is not signed in is sent to the sign-in page", async ({ page }) => {
    await page.goto("/");
    await expect(page).toHaveURL(/\/login$/);
    await expect(page.getByRole("heading", { level: 1, name: "Winnowbox" })).toBeVisible();
    await expect(page.getByLabel("Email")).toBeFocused();
    await expect(page.getByRole("button", { name: "Sign in" })).toBeDisabled();
    // no mail and no navigation behind the login page
    await expect(page.getByRole("navigation", { name: "Main" })).toHaveCount(0);
  });

  test("every page asks for the password, and the API answers 401 with no session", async ({ page, request }) => {
    for (const path of ["/actions", "/settings", "/classification"]) {
      await page.goto(path);
      await expect(page).toHaveURL(/\/login$/);
    }
    expect((await request.get("/api/inbox")).status()).toBe(401);
  });

  test("a wrong password is refused with a message and nothing opens", async ({ page, allowConsole }) => {
    allowConsole(httpError(401, "/api/login"));
    await page.goto("/login");
    await page.getByLabel("Email").fill(EMAIL);
    await page.getByLabel("Password").fill("not-the-password-0123456789");
    await page.getByRole("button", { name: "Sign in" }).click();
    await expect(page.getByRole("alert")).toHaveText("That email or password isn't right.");
    await expect(page).toHaveURL(/\/login$/);
    await expect(page.getByLabel("Password")).toHaveAttribute("aria-invalid", "true");
    await expect(page.getByRole("navigation", { name: "Main" })).toHaveCount(0);
  });

  test("the right password opens the inbox, and the password never reaches the page", async ({ page }) => {
    await page.goto("/login");
    await page.getByLabel("Email").fill(EMAIL);
    await page.getByLabel("Password").fill(PASSWORD);
    await page.getByRole("button", { name: "Sign in" }).click();
    await expect(page).toHaveURL(/\/$/);
    await expect(page.getByRole("heading", { level: 2, name: /^Uncategorized/ })).toBeVisible();
    expect(await page.content()).not.toContain(PASSWORD);
    expect(await page.evaluate(() => JSON.stringify({ ...localStorage, ...sessionStorage }))).not.toContain(PASSWORD);
  });

  test("Enter in the password box signs in, so the whole step works by keyboard", async ({ page }) => {
    await page.goto("/login");
    await page.keyboard.type(EMAIL);
    await page.keyboard.press("Tab");
    await page.keyboard.type(PASSWORD);
    await page.keyboard.press("Enter");
    await expect(page.getByRole("heading", { level: 2, name: /^Uncategorized/ })).toBeVisible();
  });

  test("a page asked for before signing in is shown after signing in", async ({ page }) => {
    await page.goto("/settings");
    await expect(page).toHaveURL(/\/login$/);
    await page.getByLabel("Email").fill(EMAIL);
    await page.getByLabel("Password").fill(PASSWORD);
    await page.getByRole("button", { name: "Sign in" }).click();
    await expect(page.getByRole("heading", { level: 1, name: "Settings" })).toBeVisible();
  });

  test("a sixth wrong try in a row is locked out, with a message that says to wait", async ({ page, allowConsole }) => {
    allowConsole(httpError(401, "/api/login"));
    allowConsole(httpError(429, "/api/login"));
    await page.goto("/login");
    await page.getByLabel("Email").fill(EMAIL);
    const box = page.getByLabel("Password");
    for (let attempt = 1; attempt <= 5; attempt++) {
      await box.fill(`wrong-password-number-${attempt}`);
      await page.getByRole("button", { name: "Sign in" }).click();
      await expect(page.getByRole("alert")).toHaveText("That email or password isn't right.");
      await expect(page.getByRole("button", { name: "Sign in" })).toBeEnabled();
    }
    await box.fill(PASSWORD); // even the right password waits once the limit is reached
    await page.getByRole("button", { name: "Sign in" }).click();
    await expect(page.getByRole("alert")).toContainText(/Too many tries/);
    await expect(page.getByRole("navigation", { name: "Main" })).toHaveCount(0);
  });
});

test("signing out returns to the sign-in page and closes the inbox for good", async ({ page, allowConsole }) => {
  allowConsole(httpError(401, "/api/session")); // the page asks who is signed in, and is told nobody
  await openInbox(page);
  await page.getByRole("button", { name: "Sign out" }).click();
  await expect(page).toHaveURL(/\/login$/);
  await page.goto("/");
  await expect(page).toHaveURL(/\/login$/);
  await page.goBack();
  await expect(page.getByRole("navigation", { name: "Main" })).toHaveCount(0);
  // the browser's own session is gone: its cookie no longer opens the API
  expect((await page.request.get("/api/inbox")).status()).toBe(401);
});
