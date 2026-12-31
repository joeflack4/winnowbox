import AxeBuilder from "@axe-core/playwright";
import { expect, httpError, PASSWORD, test } from "../helpers/app";

test.use({ signedIn: false });

test("the hosted AI is off until switched on under Privacy, with its limit said first", async ({ page, baseURL, hooks }) => {
  const origin = new URL(baseURL ?? "").origin;
  const signUp = await page.request.post("/api/signup", {
    data: { email: "new@example.com", password: PASSWORD, features: ["inbox", "fresh_start"] },
    headers: { Origin: origin },
  });
  expect(signUp.status()).toBe(204);

  await page.goto("/settings#privacy");
  const now = page.getByRole("status", { name: "Who reads your email now" });
  const hosted = page.getByRole("switch", { name: "Use Winnowbox’s hosted AI" });
  await expect(now).toContainText("No outside AI.");
  await expect(hosted).toBeDisabled(); // this deployment has no model for it
  await expect(page.getByText("Not available yet")).toBeVisible();

  await hooks.hostedAi();
  await page.reload();
  await expect(hosted).not.toBeChecked();
  await hosted.click();
  const ask = page.getByRole("alertdialog", { name: "Send your email to the hosted AI?" });
  await expect(ask).toContainText("through Winnowbox's servers to our model provider, Hugging Face, and on to DeepInfra");
  await expect(ask).toContainText(/\$10\.00 a day, about [\d,]+ actions \(estimate\)/);
  await ask.getByRole("button", { name: "Agree and switch on" }).click();
  await expect(hosted).toBeChecked();
  await expect(now).toContainText("Winnowbox's hosted AI.");
  const scan = await new AxeBuilder({ page }).analyze();
  expect(scan.violations.map((v) => `${v.id} ${v.nodes[0]?.target.join(" ")}`)).toEqual([]);
  const overflow = await page.evaluate(() => document.documentElement.scrollWidth - document.documentElement.clientWidth);
  expect(overflow).toBeLessThanOrEqual(0);

  await page.getByRole("navigation", { name: "Main" }).getByRole("link", { name: "Fresh Start" }).click();
  await expect(page.getByText("This uses Winnowbox’s hosted AI")).toBeVisible();
  await expect(page.getByText("Demo: 100 emails in total")).toHaveCount(0);
  await page.getByRole("button", { name: "Start" }).click();
  await expect(page.getByRole("heading", { name: "Done reading" })).toBeVisible();

  await page.getByRole("navigation", { name: "Main" }).getByRole("link", { name: "Settings" }).click();
  await expect(page.getByText(/Used today:\s*(\$0\.\d+|less than)/)).toBeVisible();
  await hosted.click();
  await expect(hosted).not.toBeChecked();
  await expect(now).toContainText("No outside AI.");
});

for (const [width, height] of [
  [320, 568],
  [667, 375],
] as const) {
  test(`what is agreed to can be read and agreed on a ${width}x${height} screen, after it changed too`, async ({ page, baseURL, hooks, allowConsole }) => {
    allowConsole(httpError(409, "/api/ai/hosted")); // the refused old version
    const origin = new URL(baseURL ?? "").origin;
    const signUp = await page.request.post("/api/signup", {
      data: { email: "small@example.com", password: PASSWORD, features: ["inbox"] },
      headers: { Origin: origin },
    });
    expect(signUp.status()).toBe(204);
    await hooks.hostedAi();
    await page.setViewportSize({ width, height });

    // The first answer carries an old version, as after the text changed while the page was open.
    let old = true;
    await page.route("**/api/ai/hosted", async (route) => {
      if (route.request().method() !== "GET" || !old) return route.continue();
      old = false;
      const response = await route.fetch();
      await route.fulfill({ response, json: { ...(await response.json()), version: "old", statement: "An old text." } });
    });
    await page.goto("/settings#privacy");
    const hosted = page.getByRole("switch", { name: "Use Winnowbox’s hosted AI" });
    const ask = page.getByRole("alertdialog", { name: "Send your email to the hosted AI?" });
    const agree = ask.getByRole("button", { name: "Agree and switch on" });
    await hosted.click();
    await expect(ask).toContainText("An old text.");
    await agree.click();
    await expect(page.getByText("What you agree to has changed. Read it again, then switch on.", { exact: true })).toBeVisible();

    await hosted.click();
    await expect(ask).toContainText("Hugging Face"); // loaded again
    await expect(ask.getByRole("heading")).toBeInViewport({ ratio: 1 });
    await expect(agree).toBeInViewport({ ratio: 1 });
    await expect(ask.getByRole("button", { name: "Cancel" })).toBeInViewport({ ratio: 1 });
    await ask.getByText("Turning this on").evaluate((e) => (e.scrollTop = e.scrollHeight));
    await agree.click();
    await expect(hosted).toBeChecked();
  });
}
