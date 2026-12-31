import { expect, GOOGLE_URL, PASSWORD, test } from "../helpers/app";
import { openPage, openRowMenu, row } from "../helpers/ui";

test.describe("a person's own AI account", () => {
  test.use({ signedIn: false });

  test("a person connects a key, chooses it, and a skill and Fresh Start use it; removing it goes back to nobody", async ({ page }) => {
    await page.goto("/signup");
    await page.getByLabel("Email").fill("own-ai@example.com");
    await page.getByLabel("Password", { exact: true }).fill(PASSWORD);
    await page.getByRole("checkbox", { name: "Fresh Start" }).check();
    await page.getByRole("checkbox", { name: /inbox/i }).check();
    await page.getByRole("button", { name: "Create account" }).click();
    const nav = page.getByRole("navigation", { name: "Main" });
    await nav.getByRole("link", { name: "Settings" }).click();

    const card = page.getByRole("region", { name: "Your AI" });
    const form = card.getByRole("form", { name: "Connect an AI account" });
    await form.getByLabel("Connect").selectOption("openai");
    await expect(form).toContainText("Emails go to OpenAI.");
    await form.getByLabel("API key").fill("demo-made-up-key-WXYZ");
    await form.getByRole("button", { name: "Connect" }).click();

    const connected = card.getByRole("listitem", { name: "OpenAI" });
    await expect(connected).toContainText("key ending WXYZ");
    await expect(card).not.toContainText("demo-made-up-key");
    await connected.getByRole("button", { name: "Test" }).click();
    await expect(connected.getByRole("status")).toContainText("It works.");
    await connected.getByRole("button", { name: "Use this" }).click();
    const question = page.getByRole("alertdialog", { name: "Send your emails to OpenAI?" });
    await question.getByRole("button", { name: "Use OpenAI" }).click();
    await expect(connected).toContainText("In use");

    await page.goto("/skills");
    await expect(page.getByText("the emails it reads go to OpenAI")).toBeVisible();
    const skill = page.getByRole("listitem", { name: "Draft a reply" });
    await skill.getByRole("button", { name: "Add as a button" }).click();
    await expect(skill.getByText("Added")).toBeVisible(); // openPage reloads: that would cut the request off
    await openPage(page, "Inbox");
    const menu = await openRowMenu(page, row(page, "Your rent review for next year").first());
    await menu.getByRole("menuitem", { name: "Draft a reply" }).click();
    await page.getByRole("alertdialog").getByRole("button", { name: "Run the skill" }).click();
    await expect(page.getByRole("dialog").getByTestId("skill-answer")).toContainText("You wrote:");
    await page.getByRole("dialog").getByRole("button", { name: "Close" }).click();

    await nav.getByRole("link", { name: "Fresh Start" }).click();
    await expect(page.getByText("This runs on your own AI account")).toBeVisible();
    await page.getByRole("button", { name: "Start" }).click();
    await expect(page.getByRole("button", { name: /^Approve/ }).first()).toBeVisible({ timeout: 20_000 });

    await nav.getByRole("link", { name: "Settings" }).click();
    await connected.getByRole("button", { name: "Remove" }).click();
    await page.getByRole("alertdialog").getByRole("button", { name: "Remove" }).click();
    await expect(connected).toHaveCount(0);
    await expect(card.getByRole("status", { name: "Who answers now" })).toContainText("No AI of yours.");
  });
});

test.describe("signing in", () => {
  test.use({ otherOrigins: [GOOGLE_URL] }); // the stand-in answers as OpenRouter too

  test("signing in with OpenRouter connects it, with no key to paste", async ({ page }) => {
    await page.goto("/settings");
    const card = page.getByRole("region", { name: "Your AI" });
    await card.getByRole("form", { name: "Connect an AI account" }).getByLabel("Connect").selectOption("openrouter");
    await card.getByRole("button", { name: "Sign in with OpenRouter" }).click();
    await page.getByRole("link", { name: "Authorize" }).click();
    await expect(page).toHaveURL(/\/settings$/);
    await expect(card.getByRole("listitem", { name: "OpenRouter" })).toContainText("key ending S1GN");
  });
});
