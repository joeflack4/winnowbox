import type { Page } from "@playwright/test";
import { expect, PASSWORD, test } from "../helpers/app";
import { openInbox, openPage, openRowMenu, row } from "../helpers/ui";

const LUNCH = "Lunch on Thursday?";
const NOT_KEPT = "Winnowbox doesn't save this answer.";

test("a skill from the gallery answers at once, the answer is not kept, and it can be run again", async ({ page }) => {
  await openInbox(page);
  await openPage(page, "Actions");
  await page.getByRole("link", { name: "Skill gallery: add a ready-made one" }).click();
  const card = page.getByRole("listitem", { name: "Draft a reply" });
  await expect(card).toContainText("It can't send, delete, archive or label.");
  await card.getByRole("button", { name: "Add as a button" }).click();
  await expect(card.getByText("Added")).toBeVisible();

  await openPage(page, "Inbox");
  const menu = await openRowMenu(page, row(page, LUNCH).first());
  await menu.getByRole("menuitem", { name: "Draft a reply" }).click();
  const answer = page.getByRole("dialog").getByTestId("skill-answer");
  await expect(answer).toContainText("Are you free for lunch on Thursday?");
  await expect(page.getByRole("dialog")).toContainText(NOT_KEPT);

  await page.reload(); // the answer was only in the page
  await openPage(page, "Runs");
  const run = page.getByRole("list", { name: "Runs" }).locator(":scope > li").filter({ hasText: "Draft a reply" });
  await run.getByRole("button", { expanded: false }).click();
  await expect(run).toContainText("The answer isn't here any more");
  await expect(run).toContainText(LUNCH);
  await run.getByRole("button", { name: "Run again" }).click();
  await page.getByRole("dialog").getByRole("button", { name: "Close" }).click();
  await expect(page.getByRole("list", { name: "Runs" }).locator(":scope > li")).toHaveCount(2);
});

test.describe("a real AI, and somebody else at this browser", () => {
  /** The server's stand-in sends nothing anywhere, so the page is told here that a real service would. */
  async function addSkill(page: Page) {
    await page.route("**/api/skill-library", async (route) => {
      const response = await route.fetch();
      await route.fulfill({ response, json: { ...((await response.json()) as object), ai_service: "Hugging Face", ai_passes_on: true } });
    });
    await openInbox(page);
    await page.goto("/skills");
    await expect(page.getByText("go to Hugging Face and to the company that runs the AI model there")).toBeVisible();
    const card = page.getByRole("listitem", { name: "Draft a reply" });
    await card.getByRole("button", { name: "Add as a button" }).click();
    await expect(card.getByText("Added")).toBeVisible();
    await openPage(page, "Inbox");
  }

  async function draftReply(page: Page) {
    const menu = await openRowMenu(page, row(page, LUNCH).first());
    await menu.getByRole("menuitem", { name: "Draft a reply" }).click();
  }

  /** Somebody else signs up in this browser and opens the app in another tab. Ends when the first tab shows them. */
  async function somebodyElse(page: Page) {
    const freshStart = page.getByRole("navigation", { name: "Main", includeHidden: true }).getByRole("link", { name: "Fresh Start", includeHidden: true });
    await expect(freshStart).toHaveCount(1);
    const origin = new URL(page.url()).origin;
    const data = { email: "sam@example.com", password: PASSWORD, features: ["inbox"] };
    const signUp = await page.context().request.post("/api/signup", { data, headers: { Origin: origin } });
    expect(signUp.ok()).toBe(true);
    const other = await page.context().newPage();
    await other.goto("/"); // it sees another person, erases the saved mail, and so the first tab asks who is here
    // The owner has Fresh Start and this person doesn't, so its link going is the first tab learning who is here.
    await expect(freshStart).toHaveCount(0);
    await other.close();
  }

  test("is said before the first run, and an answer on the screen goes when somebody else signs in", async ({ page }) => {
    let runs = 0;
    page.on("request", (request) => (runs += /\/api\/actions\/[^/]+\/run$/.test(request.url()) ? 1 : 0));
    await addSkill(page);
    await draftReply(page);
    const question = page.getByRole("alertdialog", { name: "Send this email to an AI?" });
    await expect(question).toContainText("Hugging Face");
    await question.getByRole("button", { name: "Cancel" }).click();
    expect(runs).toBe(0);
    await draftReply(page);
    await question.getByRole("button", { name: "Run the skill" }).click();
    const answer = page.getByTestId("skill-answer");
    await expect(answer).toContainText("Are you free for lunch on Thursday?");

    await somebodyElse(page);
    await expect(answer).toHaveCount(0);
  });

  test("an answer that arrives after somebody else signed in is dropped", async ({ page, holdRequest }) => {
    await addSkill(page);
    const held = await holdRequest(/\/api\/actions\/[^/]+\/run$/, { method: "POST", stage: "response" });
    await draftReply(page);
    await page.getByRole("alertdialog").getByRole("button", { name: "Run the skill" }).click();
    await expect.poll(() => held.seen()).toBe(1);

    await somebodyElse(page);
    const arrived = page.waitForResponse(/\/run$/);
    await held.release();
    await arrived;
    await page.waitForTimeout(1000); // long enough for a dialog to open, were the answer kept
    await expect(page.getByTestId("skill-answer")).toHaveCount(0);
    await expect(page.getByRole("dialog")).toHaveCount(0);
  });
});
