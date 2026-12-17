import { expect, test } from "../helpers/app";
import { apiChange, labelIds, openInbox, row, section, toasts } from "../helpers/ui";

const LUNCH = "Lunch on Thursday?"; // Uncategorized, no labels
const CONTRACT = "Contract needs your signature"; // Uncategorized, priority:high
const picker = (page: import("@playwright/test").Page, title: RegExp | string) => page.getByRole("group", { name: title });
const labelButton = (page: import("@playwright/test").Page, subject: string, key = "Uncategorized") =>
  row(section(page, key), subject).getByRole("button", { name: "Label", exact: true });

test.beforeEach(async ({ page }) => {
  await openInbox(page);
});

test("the menu lists the labels with the email's own ticked", async ({ page }) => {
  await labelButton(page, CONTRACT).click();
  const menu = picker(page, /^Labels for Contract/);
  await expect(menu.getByRole("checkbox", { name: "priority:high" })).toBeChecked();
  await expect(menu.getByRole("checkbox", { name: "priority:low" })).not.toBeChecked();
  await expect(menu.getByRole("checkbox", { name: "news" })).not.toBeChecked();
  await expect(menu.getByRole("checkbox", { name: /^\?/ })).toHaveCount(0); // no ?label the email does not have
});

test("ticking adds at once, unticking removes at once, there is no Save, and the menu stays open", async ({ page }) => {
  await labelButton(page, CONTRACT).click();
  const menu = picker(page, /^Labels for Contract/);
  await expect(menu.getByRole("button", { name: /^Save/ })).toHaveCount(0);
  await menu.getByRole("checkbox", { name: "priority:low" }).check();
  await expect(menu.getByRole("checkbox", { name: "priority:low" })).toBeChecked();
  await expect(menu.getByRole("status")).toHaveCount(0); // the spinner is gone: Gmail confirmed
  const ids = await labelIds(page);
  const threadLabels = async () => (await (await page.request.get("/api/inbox")).json()).threads.t09.label_ids as string[];
  expect(await threadLabels()).toEqual(expect.arrayContaining([ids["priority:high"], ids["priority:low"]]));
  await menu.getByRole("checkbox", { name: "priority:high" }).uncheck();
  await expect.poll(threadLabels).not.toContain(ids["priority:high"]);
  await expect(menu).toBeVisible();
});

test("a failed change shows why and the tick goes back", async ({ page, hooks, allowConsole }) => {
  allowConsole(/\/api\/threads\/labels/);
  await labelButton(page, LUNCH).click();
  const menu = picker(page, /^Labels for Lunch/);
  await hooks.failNext("modify_thread", "unavailable");
  await menu.getByRole("checkbox", { name: "priority:low" }).check();
  await expect(menu.getByRole("alert")).toContainText("The tick went back.");
  await expect(menu.getByRole("checkbox", { name: "priority:low" })).not.toBeChecked();
});

test("the tick shows a spinner until Gmail answers", async ({ page, holdRequest }) => {
  const held = await holdRequest(/\/api\/threads\/labels$/, { stage: "response" });
  await labelButton(page, LUNCH).click();
  const menu = picker(page, /^Labels for Lunch/);
  await menu.getByRole("checkbox", { name: "priority:low" }).check();
  await expect.poll(() => held.seen()).toBe(1);
  await expect(menu.getByRole("status")).toContainText("Saving priority:low");
  await held.release();
  await expect(menu.getByRole("status")).toHaveCount(0);
});

test("the menu stays open and usable when the email moves to another section, and focus is not lost", async ({ page }) => {
  await labelButton(page, LUNCH).click();
  const menu = picker(page, /^Labels for Lunch/);
  await menu.getByRole("checkbox", { name: "finance" }).check(); // a group label: the email leaves Uncategorized
  await expect(row(section(page, "finance"), LUNCH)).toBeVisible();
  await expect(row(section(page, "Uncategorized"), LUNCH)).toHaveCount(0);
  await expect(menu).toBeVisible();
  await expect(menu.getByRole("checkbox", { name: "finance" })).toBeChecked();
  expect(await page.evaluate(() => !!document.activeElement?.closest("[role=dialog]"))).toBe(true); // focus stayed in the menu
  // it still works, and sits next to the row's new place
  await menu.getByRole("checkbox", { name: "priority:low" }).check();
  await expect(menu.getByRole("checkbox", { name: "priority:low" })).toBeChecked();
  await row(section(page, "finance"), LUNCH).scrollIntoViewIfNeeded();
  await expect
    .poll(async () => {
      const popover = (await page.getByRole("dialog", { name: "Label menu" }).boundingBox())!;
      const button = (await labelButton(page, LUNCH, "finance").boundingBox())!;
      // it sits just above or just below the row's Label button, wherever there is room
      return Math.min(Math.abs(popover.y - (button.y + button.height)), Math.abs(popover.y + popover.height - button.y));
    })
    .toBeLessThan(24); // it follows the email to its new row
  await page.keyboard.press("Escape");
  await expect(menu).toHaveCount(0);
  await expect(labelButton(page, LUNCH, "finance")).toBeFocused(); // back on the row's own button, in its new section
});

test("the menu stays open when the email leaves the inbox altogether", async ({ page }) => {
  await labelButton(page, LUNCH).click();
  const menu = picker(page, /^Labels for Lunch/);
  expect((await apiChange(page, "/api/threads/archive", { thread_ids: ["t08"] })).status).toBe(200);
  await page.evaluate(() => {
    const now = Date.now;
    Date.now = () => now() + 120_000; // the tab-focus sync waits 30 seconds between syncs
    window.dispatchEvent(new Event("focus")); // coming back to the tab syncs the inbox
  });
  await expect(row(page, LUNCH)).toHaveCount(0);
  await expect(menu).toBeVisible();
  await page.keyboard.press("Escape");
  await expect(menu).toHaveCount(0);
  await expect.poll(() => page.evaluate(() => document.activeElement?.id)).toBe("main"); // focus went to the page, not to the body
});

test("it works by keyboard: Enter opens, arrows move, Space ticks, Escape closes and focus comes back", async ({ page }) => {
  const button = labelButton(page, LUNCH);
  await button.focus();
  await page.keyboard.press("Enter");
  const menu = picker(page, /^Labels for Lunch/);
  await expect(menu).toBeVisible();
  await expect.poll(() => page.evaluate(() => !!document.activeElement?.closest("[role=dialog]"))).toBe(true);
  const first = menu.getByRole("checkbox").first();
  await first.focus();
  await page.keyboard.press("ArrowDown");
  await expect(menu.getByRole("checkbox").nth(1)).toBeFocused();
  await page.keyboard.press("ArrowUp");
  await expect(first).toBeFocused();
  const low = menu.getByRole("checkbox", { name: "priority:low" }); // not a group label, so the row stays where it is
  await low.focus();
  await page.keyboard.press("Space");
  await expect(low).toBeChecked();
  await page.keyboard.press("Escape");
  await expect(menu).toHaveCount(0);
  await expect(button).toBeFocused();
});

test("Create label makes the label and applies it", async ({ page }) => {
  await labelButton(page, LUNCH).click();
  const menu = picker(page, /^Labels for Lunch/);
  await menu.getByRole("button", { name: "Create label" }).click();
  await expect(menu.getByRole("alert")).toContainText("Enter a name");
  await menu.getByRole("textbox", { name: "New label name" }).fill("taxes");
  await menu.getByRole("button", { name: "Create label" }).click();
  await expect(menu.getByRole("checkbox", { name: "taxes" })).toBeChecked();
  expect(Object.keys(await labelIds(page))).toContain("taxes");
});

test("a ?label can only be unticked", async ({ page }) => {
  const briefing = row(section(page, "?news"), "Morning briefing");
  await briefing.getByRole("button", { name: "Label", exact: true }).click();
  const menu = picker(page, /^Labels for Morning briefing/);
  const ai = menu.getByRole("checkbox", { name: /^\?news/ });
  await expect(ai).toBeChecked();
  await ai.click();
  await expect(row(section(page, "?news"), "Morning briefing")).toHaveCount(0); // it leaves the AI section
  await expect(menu).toBeVisible();
  await expect(menu.getByRole("checkbox", { name: /^\?/ })).toHaveCount(0); // and there is no tick to put it back
});

test("it has a search box only with many labels", async ({ page }) => {
  await labelButton(page, LUNCH).click();
  const menu = picker(page, /^Labels for Lunch/);
  const count = await menu.getByRole("checkbox").count();
  if (count > 8) {
    await menu.getByRole("searchbox", { name: "Search labels" }).fill("prior");
    await expect(menu.getByRole("checkbox")).toHaveCount(6);
    await expect(menu.getByRole("checkbox", { name: "priority:high" })).toBeVisible();
  } else {
    await expect(menu.getByRole("searchbox")).toHaveCount(0);
  }
});

test("with several emails checked the bar's Label menu shows all, some and none", async ({ page }) => {
  await row(section(page, "Uncategorized"), CONTRACT).getByRole("checkbox").check(); // priority:high
  await row(section(page, "Uncategorized"), LUNCH).getByRole("checkbox").check(); // nothing
  const bar = page.getByRole("region", { name: "Bulk actions" });
  await bar.getByRole("button", { name: "Label" }).click();
  const menu = picker(page, /^Labels for 2 emails/);
  const high = menu.getByRole("checkbox", { name: "priority:high" });
  await expect(high).toHaveAttribute("aria-checked", "mixed"); // some
  await expect(menu.getByRole("checkbox", { name: "priority:low" })).not.toBeChecked(); // none
  await high.click(); // clicking "some" applies it to all
  await expect.poll(async () => {
    const threads = (await (await page.request.get("/api/inbox")).json()).threads;
    const id = (await labelIds(page))["priority:high"];
    return [threads.t09, threads.t08].every((t: { label_ids: string[] }) => t.label_ids.includes(id!));
  }).toBe(true);
  await expect(high).toBeChecked(); // now all
  await expect(bar).toContainText("2 selected"); // the selection is kept
});
