import { expect, test } from "../helpers/app";
import { openInbox, openPage, row, rowButton, section } from "../helpers/ui";

const CONTRACT = "Contract needs your signature"; // the demo Claude files it under finance
const LUNCH = "Lunch on Thursday?";
const SLOW = { timeout: 20_000 };

// The demo runner finishes by itself after a few seconds. Freezing the clock lets each test decide when.
test.beforeEach(async ({ hooks }) => {
  await hooks.freezeClock();
});

async function onlyRun(hooks: import("../helpers/app").Hooks, page: import("@playwright/test").Page) {
  await expect.poll(async () => (await hooks.activeRuns(page.context().request)).length).toBe(1);
  return (await hooks.activeRuns(page.context().request))[0]!;
}

test("the Runs tab shows a run in progress, then succeeded with its results", async ({ page, hooks }) => {
  await openInbox(page);
  await rowButton(row(section(page, "Uncategorized"), CONTRACT), "Classify").click();
  const run = await onlyRun(hooks, page);

  await page.getByRole("link", { name: "Runs", exact: true }).click();
  await expect(page.getByRole("heading", { level: 1, name: "Runs" })).toBeVisible();
  const item = page.getByTestId(`run-${run.id}`);
  await expect(item).toContainText("Classify");
  await expect(item).toContainText("In progress");
  await expect(item).toContainText(CONTRACT);

  await hooks.completeRun(run.id); // the page refreshes by itself while a run is in progress
  await expect(item).toContainText("Succeeded", SLOW);
  await expect(item).not.toContainText(run.id); // the ID shows only once the run is expanded
  await item.getByRole("button").first().click();
  await expect(item.getByTestId("run-id")).toHaveText(run.id);
  await expect(item.getByRole("button", { name: "Copy run ID" })).toBeVisible();
  await expect(item.getByRole("region", { name: "Results" })).toContainText("labelled");
  await expect(item).toContainText("Finished");
});

test("a failed run says so and shows what went wrong; newest runs come first", async ({ page, hooks }) => {
  await openInbox(page);
  await rowButton(row(section(page, "Uncategorized"), LUNCH), "Classify").click();
  const first = await onlyRun(hooks, page);
  await hooks.completeRun(first.id, { status: "failed" });
  await rowButton(row(section(page, "Uncategorized"), CONTRACT), "Classify").click();
  const second = await onlyRun(hooks, page);

  await openPage(page, "Runs");
  const items = page.getByRole("list", { name: "Runs" }).getByRole("listitem");
  await expect(items).toHaveCount(2);
  await expect(items.first()).toHaveAttribute("data-testid", `run-${second.id}`);
  const failed = page.getByTestId(`run-${first.id}`);
  await expect(failed).toContainText("Failed");
  await failed.getByRole("button").first().click();
  await expect(failed.getByRole("region", { name: "Error" })).toBeVisible();
});
