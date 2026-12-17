import { expect, test } from "../helpers/app";
import { goToInbox, menuItemNames, openInbox, openRowMenu, row, rowButtonNames, section, setRowButtons, toasts } from "../helpers/ui";

const JOBS = "Your daily job matches"; // in job-hunt: Apply to jobs, List job postings, Organize, Reply, Forward
const LUNCH = "Lunch on Thursday?"; // in Uncategorized: Classify, Organize, Reply, Forward

const jobRow = (page: import("@playwright/test").Page) => row(section(page, "job-hunt"), JOBS);
const lunchRow = (page: import("@playwright/test").Page) => row(section(page, "Uncategorized"), LUNCH);

test.describe("the row's buttons", () => {
  test.beforeEach(async ({ page }) => {
    await openInbox(page);
  });

  test("by default a row shows Move to group, Label, Archive, two actions and the ellipsis", async ({ page }) => {
    expect(await rowButtonNames(lunchRow(page))).toEqual(["Move to group", "Label", "Archive", "Classify", "Organize hierarchy", "More actions"]);
    // the section's always-first action leads the actions
    expect(await rowButtonNames(jobRow(page))).toEqual(["Move to group", "Label", "Archive", "Apply to jobs", "List job postings", "More actions"]);
    // a divider separates the three fixed buttons from the actions
    await expect(lunchRow(page).getByRole("group", { name: /^Actions for / }).locator("span[aria-hidden]")).toHaveCount(1);
  });

  test("every button has a name and the ellipsis lists every action, then a line, then Delete in the danger colour", async ({ page }) => {
    const menu = await openRowMenu(page, lunchRow(page));
    expect(await menuItemNames(menu)).toEqual(["Classify", "Organize hierarchy", "Reply", "Forward", "Delete"]);
    await expect(menu.getByRole("separator")).toHaveCount(1);
    const color = await menu.getByRole("menuitem", { name: "Delete" }).evaluate((el) => getComputedStyle(el).color);
    const normal = await menu.getByRole("menuitem", { name: "Reply" }).evaluate((el) => getComputedStyle(el).color);
    expect(color).not.toBe(normal);
    await page.keyboard.press("Escape");
    // every button of the row has an accessible name (that is also its tooltip text)
    expect((await rowButtonNames(lunchRow(page))).every((name) => name.length > 0)).toBe(true);
  });

  test("Delete in the menu asks first; Cancel changes nothing, Delete moves the email to the trash", async ({ page }) => {
    const menu = await openRowMenu(page, lunchRow(page));
    await menu.getByRole("menuitem", { name: "Delete" }).click();
    const dialog = page.getByRole("alertdialog");
    await expect(dialog).toContainText("Delete this email?");
    await dialog.getByRole("button", { name: "Cancel" }).click();
    await expect(lunchRow(page)).toBeVisible();
    const again = await openRowMenu(page, lunchRow(page));
    await again.getByRole("menuitem", { name: "Delete" }).click();
    await page.getByRole("alertdialog").getByRole("button", { name: "Delete" }).click();
    await expect(lunchRow(page)).toHaveCount(0);
  });

  test("Archive acts at once", async ({ page }) => {
    await lunchRow(page).getByRole("button", { name: "Archive", exact: true }).click();
    await expect(lunchRow(page)).toHaveCount(0);
    await expect(toasts(page)).toContainText("Archived");
  });

  test("Move to group marks the current group, offers Uncategorized, and moves the email", async ({ page }) => {
    const digest = row(section(page, "news"), "Weekly roundup: ten links worth your time");
    await digest.getByRole("button", { name: "Move to group" }).click();
    await expect(page.getByRole("menuitemcheckbox", { name: "news" })).toBeChecked();
    await expect(page.getByRole("menuitemcheckbox", { name: "Uncategorized" })).not.toBeChecked();
    await page.getByRole("menuitemcheckbox", { name: "Uncategorized" }).click();
    await expect(row(section(page, "Uncategorized"), "Weekly roundup: ten links worth your time")).toBeVisible();
    await expect(digest).toHaveCount(0);
  });

  test("Move to group keeps priority labels", async ({ page }) => {
    const contract = row(section(page, "Uncategorized"), "Contract needs your signature"); // has priority:high
    await contract.getByRole("button", { name: "Move to group" }).click();
    await page.getByRole("menuitemcheckbox", { name: "finance" }).click();
    const moved = row(section(page, "finance"), "Contract needs your signature");
    await expect(moved).toBeVisible();
    await expect(moved).toContainText("high"); // the priority chip stayed
  });
});

test.describe("Buttons on each row (Settings)", () => {
  for (const n of [1, 3, 5, 10]) {
    test(`with ${n}: the row shows the first ${n} of Move, Label, Archive and the actions, and the rest are in the ellipsis`, async ({ page }, testInfo) => {
      await openInbox(page);
      await setRowButtons(page, n);
      await goToInbox(page);
      const phone = testInfo.project.name === "phone-390";
      const sequence = ["Move to group", "Label", "Archive", "Apply to jobs", "List job postings", "Organize hierarchy", "Reply", "Forward"];
      const fits = phone ? 7 : 10; // a 390 px phone fits seven buttons and the ellipsis at 36 px each
      const shown = sequence.slice(0, Math.min(n, fits));
      expect(await rowButtonNames(jobRow(page))).toEqual([...shown, "More actions"]);
      // the menu: cut-off fixed buttons, a line, every action, a line, Delete
      const menu = await openRowMenu(page, jobRow(page));
      const names = await menuItemNames(menu);
      const cutFixed = ["Move to group", "Label…", "Archive"].slice(Math.min(shown.filter((s) => ["Move to group", "Label", "Archive"].includes(s)).length, 3));
      expect(names).toEqual([...cutFixed, "Apply to jobs", "List job postings", "Organize hierarchy", "Reply", "Forward", "Delete"]);
      await expect(menu.getByRole("separator")).toHaveCount(cutFixed.length > 0 ? 2 : 1);
      await page.keyboard.press("Escape");
      // the server holds it
      const settings = await (await page.request.get("/api/settings")).json();
      expect(settings.row_buttons).toBe(n);
    });
  }

  test("the stepper stops at 1 and at 10, and the server refuses anything else", async ({ page }) => {
    await openInbox(page);
    await setRowButtons(page, 1);
    const group = page.getByRole("group", { name: "Buttons on each row" });
    await expect(group.getByRole("button", { name: "Fewer buttons" })).toBeDisabled();
    await setRowButtons(page, 10);
    await expect(group.getByRole("button", { name: "More buttons" })).toBeDisabled();
    for (const bad of [0, 11, 2.5, "5"]) {
      const { csrf_token } = (await (await page.request.get("/api/session")).json()) as { csrf_token: string };
      const response = await page.request.patch("/api/settings", {
        data: { row_buttons: bad },
        headers: { "X-CSRF-Token": csrf_token, "Idempotency-Key": crypto.randomUUID(), Origin: new URL(page.url()).origin },
      });
      expect(response.status(), String(bad)).toBe(422);
    }
    expect((await (await page.request.get("/api/settings")).json()).row_buttons).toBe(10);
  });

  test("the action order names the places: with 5 the first two actions, with 3 none", async ({ page }) => {
    await openInbox(page);
    await setRowButtons(page, 5);
    const list = page.getByRole("list", { name: "Action order" });
    await expect(list.getByText("Shown as buttons")).toHaveCount(2);
    await expect(page.getByText(/Move to group, Label, Archive and Delete are always shown/)).toBeVisible();
    await expect(list).not.toContainText("Archive");
    await setRowButtons(page, 3);
    await expect(page.getByRole("list", { name: "Action order" }).getByText("Shown as buttons")).toHaveCount(0);
  });

  test("from the ellipsis, a cut-off Label opens the same menu, and a cut-off Archive acts at once", async ({ page }) => {
    await openInbox(page);
    await setRowButtons(page, 1);
    await goToInbox(page);
    expect(await rowButtonNames(lunchRow(page))).toEqual(["Move to group", "More actions"]);
    const menu = await openRowMenu(page, lunchRow(page));
    expect((await menuItemNames(menu)).slice(0, 2)).toEqual(["Label…", "Archive"]);
    await menu.getByRole("menuitem", { name: /^Label/ }).click();
    const labels = page.getByRole("group", { name: /^Labels for Lunch/ });
    await expect(labels).toBeVisible();
    await expect(labels.getByRole("checkbox", { name: "priority:low" })).not.toBeChecked();
    await page.keyboard.press("Escape");
    const again = await openRowMenu(page, lunchRow(page));
    await again.getByRole("menuitem", { name: "Archive" }).click();
    await expect(lunchRow(page)).toHaveCount(0);
  });
});

test("on a phone no row scrolls the page sideways and every button is at least 36 px", async ({ page }, testInfo) => {
  test.skip(testInfo.project.name !== "phone-390", "a phone-only check");
  await openInbox(page);
  await setRowButtons(page, 10);
  await goToInbox(page);
  const group = jobRow(page).getByRole("group", { name: /^Actions for / });
  const boxes = await group.getByRole("button").evaluateAll((all) => all.map((b) => b.getBoundingClientRect().toJSON()));
  expect(boxes).toHaveLength(8); // seven buttons and the ellipsis
  for (const box of boxes) {
    expect(box.width).toBeGreaterThanOrEqual(36);
    expect(box.height).toBeGreaterThanOrEqual(36);
  }
  expect(new Set(boxes.map((b) => Math.round(b.top))).size).toBe(1); // all on one line
  const overflow = await page.evaluate(() => document.documentElement.scrollWidth - document.documentElement.clientWidth);
  expect(overflow).toBeLessThanOrEqual(0);
  const last = boxes.at(-1)!;
  expect(last.right).toBeLessThanOrEqual(390);
});
