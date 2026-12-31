import AxeBuilder from "@axe-core/playwright";
import { expect, PASSWORD, test } from "../helpers/app";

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
