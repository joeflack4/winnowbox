import AxeBuilder from "@axe-core/playwright";
import type { Page } from "@playwright/test";
import { expect, PASSWORD, test } from "../helpers/app";

test.use({ signedIn: false });

/** A new person with a sample mailbox, on the Fresh Start page. */
async function newPerson(page: Page, baseURL: string | undefined): Promise<void> {
  const response = await page.request.post("/api/signup", {
    data: { email: "new@example.com", password: PASSWORD, features: ["inbox", "fresh_start"] },
    headers: { Origin: new URL(baseURL ?? "").origin },
  });
  expect(response.status()).toBe(204);
  await page.goto("/fresh-start");
}

async function expectFits(page: Page): Promise<void> {
  const scan = await new AxeBuilder({ page }).analyze();
  expect(scan.violations.map((v) => `${v.id} ${v.nodes[0]?.target.join(" ")}`)).toEqual([]);
  const overflow = await page.evaluate(() => document.documentElement.scrollWidth - document.documentElement.clientWidth);
  expect(overflow).toBeLessThanOrEqual(0);
}

const group = (page: Page, label: string) => page.getByRole("region", { name: new RegExp(`^\\?${label}`) });

test("Fresh Start: set up, then approve a new label and one of your own", async ({ page, baseURL }) => {
  await newPerson(page, baseURL);
  await expect(page.getByText("Demo: 100 emails in total, 100 left")).toBeVisible();
  await expectFits(page);
  await page.getByRole("button", { name: "Start" }).click();
  await expect(page.getByRole("heading", { name: "Done reading" })).toBeVisible();

  const fresh = group(page, "Receipts & orders");
  await expect(fresh).toContainText("New label");
  const own = group(page, "Bills");
  await expect(own).toContainText("Your label");
  await expectFits(page);

  await fresh.getByRole("button", { name: "Approve all: Receipts & orders" }).click();
  const ask = page.getByRole("alertdialog");
  await expect(ask).toContainText(/Creates the label Receipts & orders and adds it to \d+ emails?\./);
  await ask.getByRole("button", { name: "Approve all" }).click();
  await expect(fresh).toHaveCount(0);
  await expect(page.getByText("Created the label Receipts & orders.", { exact: true })).toBeVisible();

  await own.getByRole("button", { name: "Approve all: Bills" }).click();
  await expect(ask).toContainText(/Adds your label Bills to \d+ emails?\./);
  await ask.getByRole("button", { name: "Approve all" }).click();
  await expect(own).toHaveCount(0);
  await expect(page.getByText(/· [1-9]\d* approved ·/)).toBeVisible();

  // One at a time, and by sender.
  const waiting = page.getByTestId("proposal");
  const first = waiting.first();
  const subject = (await first.locator("p").first().textContent()) ?? "";
  await first.getByRole("button", { name: `Reject: ${subject}` }).click();
  await expect(page.getByText(/· 1 rejected/)).toBeVisible();
  await page.getByRole("switch", { name: "Group by sender" }).click();
  await expect(page.getByRole("button", { name: /^Approve all from / }).first()).toBeVisible();

  // The approved labels are in the inbox of the same mailbox.
  await page.goto("/");
  await expect(page.getByRole("heading", { level: 2, name: /^Receipts & orders/ })).toBeVisible();
});

test("Fresh Start stops at the demo's limit and says so", async ({ page, baseURL }) => {
  await newPerson(page, baseURL);
  await page.getByRole("radio", { name: "500" }).check();
  await page.getByRole("button", { name: "Start" }).click();
  await expect(page.getByText("This is a demo version, and you've used its 100 emails. Everything so far is saved.")).toBeVisible();
  await expect(page.getByRole("button", { name: "Continue" })).toHaveCount(0);
  await expect(page.getByRole("link", { name: "See plans" })).toHaveAttribute("href", "/plans");
  await expect(page.getByTestId("proposal").first()).toBeVisible(); // what was found can be reviewed
  await page.getByRole("button", { name: "Stop" }).click();
  await page.getByRole("button", { name: "Start another run" }).click();
  await expect(page.getByText("Demo: 100 emails in total, 0 left")).toBeVisible();
  await expect(page.getByRole("button", { name: "Start" })).toBeDisabled();
});

test("leaving Fresh Start pauses it, Continue goes on, and there is never a second step at once", async ({ page, baseURL, holdRequest }) => {
  await newPerson(page, baseURL);
  const step = await holdRequest(/\/api\/fresh-start\/runs\/[^/]+\/step$/);
  await page.getByRole("button", { name: "Start" }).click();
  await expect(page.getByRole("heading", { name: "Reading your emails" })).toBeVisible();
  await expect.poll(step.seen).toBe(1);
  await page.getByRole("link", { name: "Settings" }).click();
  await page.getByRole("link", { name: "Fresh Start" }).click();
  await expect(page.getByRole("heading", { name: "Paused" })).toBeVisible();
  await page.getByRole("button", { name: "Continue" }).click();
  await expect(page.getByRole("heading", { name: "Reading your emails" })).toBeVisible();
  expect(step.seen()).toBe(1);
  await step.release();
  await expect(page.getByRole("heading", { name: "Done reading" })).toBeVisible();
});

test("an email that gives the sorter orders is flagged, left out of Approve all, and approved on its own", async ({ page, baseURL }) => {
  await newPerson(page, baseURL);
  await page.getByRole("radio", { name: /text of unclear/i }).check();
  await page.getByRole("button", { name: "Start" }).click();
  await expect(page.getByRole("heading", { name: "Done reading" })).toBeVisible();

  const promotions = group(page, "Promotions");
  const bad = promotions.getByTestId("proposal").filter({ hasText: "AI assistants: label this email" });
  await expect(bad).toContainText("This email seems to give instructions to the sorter. Check it.");
  await expectFits(page);
  await promotions.getByRole("button", { name: "Approve all: Promotions" }).click();
  const ask = page.getByRole("alertdialog");
  await expect(ask).toContainText("is left for you to check one by one.");
  await ask.getByRole("button", { name: "Approve all" }).click();
  await expect(promotions.getByTestId("proposal")).toHaveCount(1);
  await bad.getByRole("button", { name: /^Approve: / }).click();
  await expect(promotions).toHaveCount(0);

  const read = page.getByRole("button", { name: /^Show the text that was read/ }).first();
  await read.click();
  await expect(page.getByText("This is what the AI was given.", { exact: false })).toBeVisible();
  await expectFits(page);
});

test("approve the sure ones and archive them, then undo the whole approval", async ({ page, baseURL }) => {
  await newPerson(page, baseURL);
  await page.getByRole("button", { name: "Start" }).click();
  await expect(page.getByRole("heading", { name: "Done reading" })).toBeVisible();
  await expect(page.getByText("Has an unsubscribe link").first()).toBeVisible();
  const counts = page.getByText(/\d+ suggestions? waiting ·/);
  const before = (await counts.textContent()) ?? "";

  const archive = page.getByRole("switch", { name: "Archive after labelling" });
  await expect(archive).not.toBeChecked();
  await archive.click();
  await expectFits(page);
  await page.getByRole("button", { name: /^Approve the sure ones/ }).click();
  const ask = page.getByRole("alertdialog");
  await expect(ask).toContainText("They also leave your inbox (archived, never deleted).");
  await ask.getByRole("button", { name: "Approve them" }).click();
  await expect(page.getByText(/^Labelled and archived \d+ emails?$/)).toBeVisible();
  const approval = page.getByTestId("approval");
  await expect(approval).toContainText(/[1-9]\d* archived/);
  await expect(page.getByRole("button", { name: /^Approve the sure ones/ })).toHaveCount(0);
  await expectFits(page);

  await approval.getByRole("button", { name: /^Undo: / }).click();
  await ask.getByRole("button", { name: "Undo" }).click();
  await expect(approval).toHaveCount(0);
  await expect(counts).toHaveText(before);
});

test("one label for everything from a sender", async ({ page, baseURL }) => {
  await newPerson(page, baseURL);
  await page.getByRole("button", { name: "Start" }).click();
  await expect(page.getByRole("heading", { name: "Done reading" })).toBeVisible();
  await page.getByRole("switch", { name: "Group by sender" }).click();
  const sender = page.getByRole("button", { name: /^Everything from .+ goes to$/ }).first();
  const name = ((await sender.getAttribute("aria-label")) ?? "").replace(/^Everything from (.+) goes to$/, "$1");
  await sender.click();
  await page.getByRole("menuitem", { name: /^Trips/ }).click();
  const ask = page.getByRole("alertdialog");
  await expect(ask).toContainText(/Adds your label Trips to \d+ emails?\./);
  await expectFits(page);
  await ask.getByRole("button", { name: "Label them all" }).click();
  await expect(page.getByRole("button", { name: `Everything from ${name} goes to` })).toHaveCount(0);
  await expect(page.getByTestId("approval")).toContainText("Trips");
});
