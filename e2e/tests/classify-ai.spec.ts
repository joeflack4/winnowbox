import { expect, PASSWORD, test } from "../helpers/app";
import { toasts } from "../helpers/ui";

test.describe("Classify on a person's own AI", () => {
  test.use({ signedIn: false });

  test("a new account chooses its AI, Classify all asks it a few emails at a time, and only suggests", async ({ page }) => {
    await page.goto("/signup");
    await page.getByLabel("Email").fill("sorter@example.com");
    await page.getByLabel("Password", { exact: true }).fill(PASSWORD);
    await page.getByRole("checkbox", { name: /inbox/i }).check();
    await page.getByRole("button", { name: "Create account" }).click();
    const nav = page.getByRole("navigation", { name: "Main" });
    await nav.getByRole("link", { name: "Settings" }).click();
    const card = page.getByRole("region", { name: "Your AI" });
    const form = card.getByRole("form", { name: "Connect an AI account" });
    await form.getByLabel("Connect").selectOption("openai");
    await form.getByLabel("API key").fill("demo-made-up-key-WXYZ");
    await form.getByRole("button", { name: "Connect" }).click();
    const connected = card.getByRole("listitem", { name: "OpenAI" });
    await connected.getByRole("button", { name: "Use this" }).click();
    await page.getByRole("alertdialog").getByRole("button", { name: "Use OpenAI" }).click();
    await expect(connected).toContainText("In use");

    await nav.getByRole("link", { name: "Inbox" }).click();
    const all = page.getByRole("button", { name: "Classify all" });
    await all.hover();
    await expect(page.getByRole("tooltip")).toContainText("Ask OpenAI");
    const calls: number[] = [];
    page.on("response", async (response) => {
      if (response.url().endsWith("/api/classify-all") && response.ok()) {
        const data = await response.json();
        expect(data.ai).toBe("own:OpenAI");
        calls.push(data.runs.flatMap((run: { thread_ids: string[] }) => run.thread_ids).length);
      }
    });
    await all.click();
    // Every request is paid for, so it says how many first.
    const question = page.getByRole("alertdialog", { name: "Classify all with OpenAI?" });
    await expect(question).toContainText(/\d+ emails, about \d+ requests to OpenAI, on your account/);
    await question.getByRole("button", { name: "Classify all" }).click();
    await expect(page.getByRole("button", { name: "Stop Classify all" })).toBeVisible();
    await expect(page.getByRole("button", { name: "Stop Classify all" })).toBeInViewport({ ratio: 1 });
    await expect(page.getByRole("button", { name: "Sign out" })).toBeInViewport({ ratio: 1 });
    await expect(page.getByText(/\d+ left$/).filter({ visible: true })).toBeVisible(); // on a phone too
    await expect(toasts(page)).toContainText("Classify all finished", { timeout: 20_000 });
    await expect(toasts(page)).toContainText("to confirm");
    expect(calls.length).toBeGreaterThan(1);
    expect(Math.max(...calls)).toBeLessThanOrEqual(5);
    await expect(page.getByRole("button", { name: /Confirm/ }).first()).toBeVisible();
    await expect(page.getByRole("button", { name: "Stop Classify all" })).toHaveCount(0);
  });
});
