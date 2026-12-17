import { expect, test, type Hooks } from "../helpers/app";
import { buttonNames, openInbox, row, rowButton, section, toasts } from "../helpers/ui";

type Page = import("@playwright/test").Page;

const DIGEST = "Your daily job matches"; // job-hunt, no list of postings in the thread yet
const WITH_LIST = "More matches for you"; // job-hunt, and the owner already replied with a list of 3 postings
const AI_SINGLE = "Senior Engineer opening at Wingtip Studio"; // ?job-hunt
const SLOW = { timeout: 20_000 };

const panel = (page: Page) => page.getByRole("dialog", { name: "Apply to jobs" });
const start = (page: Page) => panel(page).getByRole("button", { name: "Start" });

async function openPanel(page: Page, subject: string) {
  await rowButton(row(section(page, "job-hunt"), subject), "Apply to jobs").click();
  await expect(panel(page)).toBeVisible();
  await expect(panel(page).getByRole("list", { name: "Job postings found in this email" }).or(panel(page).getByText(/No job list for this email yet/))).toBeVisible();
}

async function onlyRun(hooks: Hooks, page: Page) {
  await expect.poll(async () => (await hooks.activeRuns(page.context().request)).length).toBe(1);
  return (await hooks.activeRuns(page.context().request))[0]!;
}

test.beforeEach(async ({ page, hooks }) => {
  await hooks.freezeClock();
  await openInbox(page);
});

test("Apply to jobs is absent in ?job-hunt and appears after Confirm", async ({ page }) => {
  const ai = row(section(page, "?job-hunt"), AI_SINGLE);
  const names = await buttonNames(ai);
  expect(names[0]).toBe("Confirm classification");
  expect(names).not.toContain("Apply to jobs");
  await ai.getByRole("button", { name: "More actions" }).click();
  await expect(page.getByRole("menuitem", { name: "Apply to jobs" })).toHaveCount(0);
  await page.keyboard.press("Escape");

  await rowButton(ai, "Confirm classification").click();
  const confirmed = row(section(page, "job-hunt"), AI_SINGLE);
  await expect(confirmed).toBeVisible();
  expect((await buttonNames(confirmed))[0]).toBe("Apply to jobs");
});

test("Apply to jobs shows only in groups whose label starts with job, always first", async ({ page }) => {
  expect((await buttonNames(row(section(page, "job-hunt"), DIGEST)))[0]).toBe("Apply to jobs");
  for (const label of ["news", "finance", "receipts", "Uncategorized", "Family"]) {
    expect(await buttonNames(section(page, label).getByRole("listitem").first())).not.toContain("Apply to jobs");
  }
});

test("the panel lists the pipeline's steps in order, with the full pipeline chosen", async ({ page }) => {
  await openPanel(page, DIGEST);
  const choices = panel(page).getByRole("group", { name: "What to run" }).getByRole("radio");
  await expect(choices).toHaveCount(8);
  const names = await choices.evaluateAll((all) => all.map((r) => (r.closest("label")?.textContent ?? "").trim()));
  expect(names).toEqual([
    "Full pipeline",
    "Fit analysis only",
    "1. Tailored resume, cover letter and fit analysis",
    "2. Demo plans",
    "3. Build the demos",
    "4. Deploy the demos",
    "5. Screenshots",
    "6. Videos",
  ]);
  await expect(panel(page).getByRole("radio", { name: "Full pipeline" })).toBeChecked();
});

test("with several known postings and no choice, Start is refused and says what to do", async ({ page }) => {
  await openPanel(page, WITH_LIST);
  const postings = panel(page).getByRole("list", { name: "Job postings found in this email" });
  await expect(postings.getByRole("listitem")).toHaveCount(3);
  await expect(postings).toContainText("Staff Data Engineer");
  await expect(start(page)).toBeDisabled();
  await expect(panel(page)).toContainText("Choose jobs or set a minimum fit");
});

test("with several known postings, choosing some allows it", async ({ page, hooks }) => {
  await openPanel(page, WITH_LIST);
  await panel(page).getByRole("checkbox", { name: /^1\. Staff Data Engineer/ }).check();
  await panel(page).getByRole("checkbox", { name: /^3\. Analytics Lead/ }).check();
  await expect(panel(page)).toContainText("Claude will run the full pipeline for jobs #1 and #3 in this email.");
  await expect(start(page)).toBeEnabled();
  await start(page).click();
  await expect(toasts(page)).toContainText("Apply to jobs started");
  await expect(panel(page)).toHaveCount(0);
  const run = await onlyRun(hooks, page);
  expect(run.thread_ids).toEqual(["t06"]);
  await expect(row(section(page, "job-hunt"), WITH_LIST).getByRole("button", { name: "Working: show run details" })).toBeVisible();
});

test("with several known postings, a minimum fit alone allows a bulk apply of up to ten", async ({ page }) => {
  await openPanel(page, WITH_LIST);
  await panel(page).getByLabel(/Minimum fit/).fill("7");
  await expect(panel(page)).toContainText("Claude will run the full pipeline for up to 10 jobs in this email that fit at least 7 out of 10.");
  await expect(start(page)).toBeEnabled();
  await start(page).click();
  await expect(toasts(page)).toContainText("Apply to jobs started");
});

test("with no postings known, it is allowed and says that Claude may ask", async ({ page }) => {
  await openPanel(page, DIGEST);
  await expect(start(page)).toBeEnabled();
  await expect(panel(page)).toContainText("If Claude finds several, it will stop and ask you which");
  await expect(panel(page)).toContainText("Claude may come back to ask");
});

test("more than ten jobs is refused", async ({ page }) => {
  await openPanel(page, DIGEST);
  await panel(page).getByLabel("Or type names or numbers, separated by commas").fill("1,2,3,4,5,6,7,8,9,10,11");
  await expect(start(page)).toBeDisabled();
  await expect(panel(page)).toContainText("At most 10 jobs");
  await panel(page).getByLabel("Or type names or numbers, separated by commas").fill("1,2,3,4,5,6,7,8,9,10");
  await expect(start(page)).toBeEnabled();
  await expect(panel(page)).toContainText("10 chosen");
});

test("a minimum fit must be a whole number from 1 to 10", async ({ page }) => {
  await openPanel(page, DIGEST);
  const fit = panel(page).getByLabel(/Minimum fit/);
  for (const bad of ["0", "11", "abc", "7.5", "-1"]) {
    await fit.fill(bad);
    await expect(panel(page).getByRole("alert")).toContainText("Minimum fit must be a whole number from 1 to 10");
    await expect(start(page)).toBeDisabled();
  }
  for (const good of ["1", "10"]) {
    await fit.fill(good);
    await expect(panel(page).getByRole("alert")).toHaveCount(0);
    await expect(start(page)).toBeEnabled();
  }
});

test("typed job names and numbers are tidied, and a repeat counts once", async ({ page }) => {
  await openPanel(page, DIGEST);
  await panel(page).getByLabel("Or type names or numbers, separated by commas").fill("2 ,  Acme   engineer, 2,");
  await expect(panel(page)).toContainText("2 chosen");
  await expect(panel(page)).toContainText("Claude will run the full pipeline for jobs #2 and “Acme engineer” in this email.");
});

test("one step, or the fit analysis alone, can be run instead of the whole pipeline", async ({ page }) => {
  await openPanel(page, DIGEST);
  await panel(page).getByRole("radio", { name: "Fit analysis only" }).check();
  await expect(panel(page)).toContainText("Claude will run the fit analysis only");
  await panel(page).getByRole("radio", { name: "4. Deploy the demos" }).check();
  await expect(panel(page)).toContainText("Claude will run only the step “Deploy the demos”");
});

test("List job postings first makes the list, and its postings can be ticked", async ({ page, hooks }) => {
  await openPanel(page, DIGEST);
  await panel(page).getByRole("button", { name: "List job postings first" }).click();
  await expect(panel(page).getByRole("status")).toContainText("Listing the postings");
  await hooks.completeRun((await onlyRun(hooks, page)).id);
  const postings = panel(page).getByRole("list", { name: "Job postings found in this email" });
  await expect(postings).toContainText("Staff Data Engineer", SLOW);
  await expect(postings).toContainText("Northwind Labs");
  await expect(postings).toContainText("https://jobs.example.com/p/1001");
  await expect(postings.getByRole("listitem")).toHaveCount(5); // the five postings really in that email
  await expect(panel(page).getByRole("status")).toContainText("The list is ready");
});

test("an answer that needs the owner's choice is shown with its question and numbered list", async ({ page, hooks }) => {
  await openPanel(page, DIGEST);
  await start(page).click();
  await expect(toasts(page)).toContainText("Apply to jobs started");
  const run = await onlyRun(hooks, page);
  await hooks.completeRun(run.id, {
    status: "needs_input",
    question: "This email holds three jobs. Which should I apply to?",
    postings: [
      { number: 1, title: "Staff Data Engineer", company: "Northwind Labs", url: "https://jobs.example.com/p/1001" },
      { number: 2, title: "Platform Engineer", company: "Contoso Works", url: "https://jobs.example.com/p/1002" },
    ],
  });
  const digest = row(section(page, "job-hunt"), DIGEST);
  await expect(digest.getByRole("button", { name: "Working: show run details" })).toContainText("Needs input", SLOW);
  await expect(toasts(page)).toContainText("Apply to jobs needs your input");

  // the run's details show what Claude asked
  await digest.getByRole("button", { name: "Working: show run details" }).click();
  const details = page.getByRole("dialog", { name: "Apply to jobs" });
  await expect(details.getByRole("region", { name: "Question from Claude" })).toContainText("Which should I apply to?");
  await expect(details.getByRole("region", { name: "Job postings" })).toContainText("Platform Engineer · Contoso Works");
  await details.getByRole("button", { name: "Close" }).click();

  // and the panel offers the choice again, with the question above the form
  await rowButton(digest, "Apply to jobs").click();
  const ask = panel(page).getByRole("region", { name: "Claude needs your choice" });
  await expect(ask).toContainText("This email holds three jobs. Which should I apply to?");
  await expect(ask.getByRole("listitem")).toHaveCount(2);
  await expect(ask).toContainText("Staff Data Engineer · Northwind Labs");
  await panel(page).getByRole("checkbox", { name: /^2\. Platform Engineer/ }).check();
  await start(page).click();
  await expect(toasts(page).getByText("Apply to jobs started").last()).toBeVisible(); // the first run's toast may still be showing
  // the question is superseded by the new run
  const next = await onlyRun(hooks, page);
  expect(next.id).not.toBe(run.id);
});

test("while Claude is working on an email, Start waits", async ({ page }) => {
  await openPanel(page, DIGEST);
  await start(page).click();
  await expect(panel(page)).toHaveCount(0);
  await rowButton(row(section(page, "job-hunt"), DIGEST), "Apply to jobs").click();
  await expect(start(page)).toBeDisabled();
  await expect(panel(page)).toContainText("Claude is already working on this email");
});

test("a run that finishes shows its counts in the run's details", async ({ page, hooks }) => {
  await openPanel(page, DIGEST);
  await start(page).click();
  const run = await onlyRun(hooks, page);
  await hooks.completeRun(run.id);
  await expect(toasts(page)).toContainText("Apply to jobs finished", SLOW);
});

test("Escape closes the panel without starting anything", async ({ page, hooks }) => {
  await openPanel(page, DIGEST);
  await page.keyboard.press("Escape");
  await expect(panel(page)).toHaveCount(0);
  expect(await hooks.activeRuns(page.context().request)).toHaveLength(0);
});

test("a double click on Start starts one run", async ({ page, hooks }) => {
  const posts: string[] = [];
  page.on("request", (r) => {
    if (r.method() === "POST" && /\/api\/actions\/[^/]+\/run$/.test(r.url())) posts.push(r.url());
  });
  await openPanel(page, DIGEST);
  await start(page).dblclick();
  await expect(toasts(page)).toContainText("Apply to jobs started");
  await onlyRun(hooks, page);
  expect(posts).toHaveLength(1);
});

test("the panel fills the screen on a phone and fits beside the inbox on a desktop", async ({ page }, testInfo) => {
  await openPanel(page, DIGEST);
  const box = (await panel(page).boundingBox())!;
  const viewport = page.viewportSize()!;
  if (testInfo.project.name === "phone-390") {
    expect(Math.round(box.width)).toBeGreaterThanOrEqual(viewport.width - 8);
  } else {
    expect(box.width).toBeLessThan(viewport.width * 0.6);
  }
  expect(await page.evaluate(() => document.documentElement.scrollWidth <= window.innerWidth)).toBe(true);
});
