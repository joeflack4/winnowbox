import AxeBuilder from "@axe-core/playwright";
import { EMAIL, expect, httpError, PASSWORD, test } from "../helpers/app";

test.describe("owner", () => {
  test("switching an account off blocks its sign-in, and switching it on lets it back", async ({ page, playwright, baseURL, allowConsole }) => {
    const origin = new URL(baseURL ?? "").origin;
    const other = await playwright.request.newContext({ baseURL, extraHTTPHeaders: { Origin: origin } });
    const signUp = await other.post("/api/signup", { data: { email: "maya@example.com", password: PASSWORD, features: ["inbox"] } });
    expect(signUp.status()).toBe(204);
    const signIn = () => other.post("/api/login", { data: { email: "maya@example.com", password: PASSWORD } });

    await page.goto("/settings");
    await page.getByRole("link", { name: "Accounts" }).click();
    await expect(page.getByRole("heading", { level: 1, name: "Accounts" })).toBeVisible();
    await expect(page.getByRole("switch", { name: `${EMAIL} is on` })).toBeDisabled();
    const maya = page.getByRole("switch", { name: "maya@example.com is on" });
    await expect(maya).toBeChecked();
    const scan = await new AxeBuilder({ page }).analyze();
    expect(scan.violations.map((v) => v.id)).toEqual([]);

    await maya.click();
    await expect(page.getByText("Switched off")).toBeVisible();
    expect((await other.get("/api/session")).status()).toBe(401);
    expect((await signIn()).status()).toBe(403);

    await maya.click();
    await expect(maya).toBeChecked();
    await expect(page.getByText("Switched off")).toHaveCount(0);
    expect((await signIn()).status()).toBe(204);

    // Anyone else gets "not found", from the page and from the API.
    await maya.click();
    await expect(maya).not.toBeChecked();
    await page.getByRole("button", { name: "Sign out" }).click();
    await expect(page).toHaveURL(/\/login$/);
    allowConsole(httpError(403, "/api/login"));
    allowConsole(httpError(401, "/api/session")); // signed out
    await page.getByLabel("Email").fill("maya@example.com");
    await page.getByLabel("Password").fill(PASSWORD);
    await page.getByRole("button", { name: "Sign in" }).click();
    await expect(page.getByRole("alert")).toHaveText("This account is switched off.");

    const stranger = await other.post("/api/signup", { data: { email: "sam@example.com", password: PASSWORD, features: ["inbox"] } });
    expect(stranger.status()).toBe(204);
    expect((await other.get("/api/owner/accounts")).status()).toBe(404);
    await other.dispose();
  });
});
