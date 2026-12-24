import AxeBuilder from "@axe-core/playwright";
import { EMAIL, expect, httpError, PASSWORD, test } from "../helpers/app";
import { openInbox, openPage, openThread, row, rowButton, section } from "../helpers/ui";

type Page = import("@playwright/test").Page;
type Locator = import("@playwright/test").Locator;

const LUNCH = "Lunch on Thursday?";

/** Press Tab until `target` has focus. Fails after a generous number of presses, so a keyboard trap shows up. */
async function tabTo(page: Page, target: Locator, key = "Tab", max = 250): Promise<void> {
  for (let i = 0; i < max; i++) {
    if (await target.evaluate((el) => el === document.activeElement)) return;
    await page.keyboard.press(key);
  }
  throw new Error("The keyboard never reached the element.");
}

async function expectNoAxeViolations(page: Page, what: string, skipRules: string[] = []): Promise<void> {
  const results = await new AxeBuilder({ page })
    .withTags(["wcag2a", "wcag2aa", "wcag21a", "wcag21aa", "wcag22aa"])
    .disableRules(skipRules)
    .analyze();
  const summary = results.violations.map((v) => `${v.id} (${v.impact}): ${v.help}\n  ${v.nodes.slice(0, 3).map((n) => n.target.join(" ")).join("\n  ")}`);
  expect(summary, `axe violations on ${what}`).toEqual([]);
}

async function expectNoHorizontalScroll(page: Page, what: string): Promise<void> {
  const overflow = await page.evaluate(() => ({
    scroll: document.documentElement.scrollWidth,
    client: document.documentElement.clientWidth,
    body: document.body.scrollWidth,
  }));
  expect(overflow.scroll, `${what}: the page scrolls sideways`).toBeLessThanOrEqual(overflow.client);
  expect(overflow.body, `${what}: the body scrolls sideways`).toBeLessThanOrEqual(overflow.client);
}

test.describe("signed out", () => {
  test.use({ signedIn: false });

  test("the sign-in page has no accessibility violations and no sideways scroll", async ({ page, allowConsole }) => {
    allowConsole(httpError(401, "/api/login"));
    await page.goto("/login");
    await expect(page.getByRole("heading", { level: 1, name: "Winnowbox" })).toBeVisible();
    await expectNoAxeViolations(page, "the sign-in page");
    await expectNoHorizontalScroll(page, "the sign-in page");
    // with an error showing, too
    await page.getByLabel("Email").fill(EMAIL);
    await page.getByLabel("Password").fill("wrong-password-for-axe-check");
    await page.keyboard.press("Enter");
    await expect(page.getByRole("alert")).toBeVisible();
    await expectNoAxeViolations(page, "the sign-in page with an error");
  });

  test("the main flow works by keyboard alone: sign in, select, open, reply, archive", async ({ page }) => {
    await page.goto("/");
    await expect(page.getByLabel("Email")).toBeFocused();
    await page.keyboard.type(EMAIL);
    await page.keyboard.press("Tab");
    await page.keyboard.type(PASSWORD);
    await page.keyboard.press("Enter");
    await expect(page.getByRole("heading", { level: 2, name: /^Uncategorized/ })).toBeVisible();

    const lunch = row(section(page, "Uncategorized"), LUNCH);
    // select with Space
    await tabTo(page, lunch.getByRole("checkbox"));
    await page.keyboard.press("Space");
    await expect(page.getByRole("region", { name: "Bulk actions" })).toContainText("1 selected");
    // open the thread with Enter on its subject
    await tabTo(page, lunch.getByRole("button", { name: LUNCH, exact: true }));
    await page.keyboard.press("Enter");
    const panel = lunch.getByRole("region", { name: `Thread: ${LUNCH}` });
    await expect(panel).toBeVisible();
    // write a reply and send it
    await tabTo(page, panel.getByRole("textbox", { name: "Message" }));
    await page.keyboard.type("Thursday is good.");
    await tabTo(page, panel.getByRole("button", { name: "Send" }));
    await page.keyboard.press("Enter");
    await expect(panel.getByRole("article")).toHaveCount(2);
    await expect(panel.getByRole("article").last()).toContainText("Thursday is good.");
    // close with Escape from inside the thread
    await tabTo(page, panel.getByRole("button", { name: /^Forward this message from/ }).first(), "Shift+Tab");
    await page.keyboard.press("Escape");
    await expect(panel).toHaveCount(0);
    // archive the email (closing the thread leaves the cursor near its row, so look backwards as well as forwards)
    await tabTo(page, rowButton(lunch, "Archive"), "Shift+Tab", 40).catch(() => tabTo(page, rowButton(lunch, "Archive")));
    await page.keyboard.press("Enter");
    await expect(row(page, LUNCH)).toHaveCount(0);
    await expect(page.getByRole("region", { name: "Bulk actions" })).toHaveCount(0);
  });
});

/** Reach the row's ellipsis menu by keyboard, open it, and go to Delete (the last item). */
async function keyboardToDelete(page: Page, lunch: Locator): Promise<void> {
  await tabTo(page, rowButton(lunch, "More actions"));
  await page.keyboard.press("Enter");
  await expect(page.getByRole("menu")).toBeVisible();
  await page.keyboard.press("End");
  await expect(page.getByRole("menuitem", { name: "Delete" })).toBeFocused();
}

test("Delete by keyboard: the question has Cancel focused, Escape cancels, Tab reaches Delete, Enter deletes", async ({ page }) => {
  await openInbox(page);
  const lunch = row(section(page, "Uncategorized"), LUNCH);
  await keyboardToDelete(page, lunch);
  await page.keyboard.press("Enter");
  const ask = page.getByRole("alertdialog");
  await expect(ask.getByRole("button", { name: "Cancel" })).toBeFocused();
  await page.keyboard.press("Escape");
  await expect(ask).toHaveCount(0);
  await expect(row(page, LUNCH)).toBeVisible(); // nothing was deleted
  await keyboardToDelete(page, lunch);
  await page.keyboard.press("Enter");
  await page.keyboard.press("Tab");
  await expect(ask.getByRole("button", { name: "Delete" })).toBeFocused();
  await page.keyboard.press("Enter");
  await expect(row(page, LUNCH)).toHaveCount(0);
});

test("a dialog traps the keyboard inside it until it is closed", async ({ page }) => {
  await openPage(page, "Actions");
  await page.getByRole("button", { name: "New action" }).focus();
  await page.keyboard.press("Enter");
  const dialog = page.getByRole("dialog", { name: "New action" });
  await expect(dialog).toBeVisible();
  for (let i = 0; i < 40; i++) {
    await page.keyboard.press("Tab");
    expect(await dialog.evaluate((d) => d.contains(document.activeElement))).toBe(true);
  }
  await page.keyboard.press("Escape");
  await expect(dialog).toHaveCount(0);
});

test("closing the New action form puts the keyboard back on the button that opened it", async ({ page }) => {
  await openPage(page, "Actions");
  await page.getByRole("button", { name: "New action" }).focus();
  await page.keyboard.press("Enter");
  await expect(page.getByRole("dialog", { name: "New action" })).toBeVisible();
  await page.keyboard.press("Escape");
  await expect(page.getByRole("dialog")).toHaveCount(0);
  await expect(page.getByRole("button", { name: "New action" })).toBeFocused();
});

test("cancelling the delete question puts the keyboard back on the row's menu button", async ({ page }) => {
  await openInbox(page);
  const lunch = row(section(page, "Uncategorized"), LUNCH);
  await keyboardToDelete(page, lunch);
  await page.keyboard.press("Enter");
  await page.keyboard.press("Escape");
  await expect(page.getByRole("alertdialog")).toHaveCount(0);
  await expect.poll(() => page.evaluate(() => !!document.activeElement?.closest("main"))).toBe(true); // not lost to the page body
  await expect(rowButton(lunch, "More actions")).toBeFocused();
});

test("deleting from the delete question leaves the keyboard inside the inbox, not on the page body", async ({ page }) => {
  await openInbox(page);
  const lunch = row(section(page, "Uncategorized"), LUNCH);
  await keyboardToDelete(page, lunch);
  await page.keyboard.press("Enter");
  await page.keyboard.press("Tab");
  await page.keyboard.press("Enter");
  await expect(row(page, LUNCH)).toHaveCount(0);
  await expect.poll(() => page.evaluate(() => document.activeElement?.tagName)).not.toBe("BODY");
  await expect.poll(() => page.evaluate(() => !!document.activeElement?.closest("main"))).toBe(true);
});

test("everything that takes focus shows where it is", async ({ page }) => {
  await openInbox(page);
  const lunch = row(section(page, "Uncategorized"), LUNCH);
  const targets: Locator[] = [
    page.getByRole("link", { name: "Skip to content" }),
    page.getByRole("link", { name: "Actions", exact: true }),
    page.getByRole("button", { name: "Sync" }),
    page.getByRole("button", { name: /^Uncategorized \d+ emails?$/ }),
    lunch.getByRole("checkbox"),
    lunch.getByRole("button", { name: LUNCH, exact: true }),
    rowButton(lunch, "Archive"),
    rowButton(lunch, "More actions"),
  ];
  for (const target of targets) {
    await target.focus();
    await page.keyboard.press("Shift+Tab"); // move away and back with the keyboard, so :focus-visible applies
    await page.keyboard.press("Tab");
    const visible = await target.evaluate((el) => {
      const style = getComputedStyle(el);
      const ring = style.outlineStyle !== "none" && parseFloat(style.outlineWidth) > 0;
      return ring || style.boxShadow !== "none" || el.matches(":focus-visible");
    });
    expect(visible, await target.evaluate((el) => `${el.tagName} ${el.getAttribute("aria-label") ?? el.textContent}`)).toBe(true);
  }
});

test.describe("every page has no accessibility violations and no sideways scroll", () => {
  test("inbox", async ({ page }) => {
    await openInbox(page);
    await expectNoAxeViolations(page, "the inbox");
    await expectNoHorizontalScroll(page, "the inbox");
  });

  test("inbox with a thread open, and the reply box with an error showing", async ({ page }) => {
    await openInbox(page);
    const panel = await openThread(page, row(section(page, "Uncategorized"), "Schedule change"), "Schedule change");
    await panel.getByRole("button", { name: "Show quoted text" }).click();
    await panel.getByRole("region", { name: "Reply" }).getByRole("button", { name: "Send" }).click();
    await expect(panel.getByRole("alert")).toBeVisible();
    await expectNoAxeViolations(page, "an open thread");
    await expectNoHorizontalScroll(page, "an open thread");
  });

  test("an open thread's buttons have their visible words in their names", async ({ page }) => {
    await openInbox(page);
    await openThread(page, row(section(page, "Uncategorized"), "Schedule change"), "Schedule change");
    // Opening scrolls the row up under the sticky header; look at the page from the top, as axe cannot judge rows hidden behind it.
    await page.evaluate(() => window.scrollTo(0, 0));
    await expectNoAxeViolations(page, "an open thread");
  });

  test("the inbox has a level-one heading", async ({ page }) => {
    await openInbox(page);
    await expect(page.getByRole("heading", { level: 1 })).toHaveCount(1);
  });

  test("inbox with the bulk bar, its menus and the delete question", async ({ page }) => {
    await openInbox(page);
    await row(section(page, "Uncategorized"), LUNCH).getByRole("checkbox").check();
    await row(section(page, "news"), "Weekly roundup: ten links worth your time").getByRole("checkbox").check();
    const bar = page.getByRole("region", { name: "Bulk actions" });
    await expect(bar).toBeVisible();
    await expectNoAxeViolations(page, "the bulk bar");
    await expectNoHorizontalScroll(page, "the bulk bar");
    await bar.getByRole("button", { name: "Move to group" }).click();
    await expect(page.getByRole("menu")).toBeVisible();
    // Radix hides the page behind an open menu with aria-hidden while focus is held inside the menu; axe cannot see that
    await expectNoAxeViolations(page, "the Move to group menu", ["aria-hidden-focus"]);
    await page.keyboard.press("Escape");
    await bar.getByRole("button", { name: "Delete" }).click();
    await expect(page.getByRole("alertdialog")).toBeVisible();
    await expectNoAxeViolations(page, "the delete question");
  });

  test("inbox with a row's ellipsis menu open", async ({ page }) => {
    await openInbox(page);
    await rowButton(row(section(page, "Uncategorized"), LUNCH), "More actions").click();
    await expect(page.getByRole("menu")).toBeVisible();
    await expectNoAxeViolations(page, "the row menu", ["aria-hidden-focus"]); // as above
  });

  test("inbox with the job panel open", async ({ page }) => {
    await openInbox(page);
    await rowButton(row(section(page, "job-hunt"), "More matches for you"), "Apply to jobs").click();
    await expect(page.getByRole("dialog", { name: "Apply to jobs" })).toBeVisible();
    await expectNoAxeViolations(page, "the job panel");
    await expectNoHorizontalScroll(page, "the job panel");
  });

  test("actions, and its new action form", async ({ page }) => {
    await openPage(page, "Actions");
    await expectNoAxeViolations(page, "the Actions page");
    await expectNoHorizontalScroll(page, "the Actions page");
    await page.getByRole("button", { name: "New action" }).click();
    await expect(page.getByRole("dialog", { name: "New action" })).toBeVisible();
    await expectNoAxeViolations(page, "the new action form");
    await expectNoHorizontalScroll(page, "the new action form");
  });

  test("settings", async ({ page }) => {
    await openPage(page, "Settings");
    await expectNoAxeViolations(page, "the Settings page");
    await expectNoHorizontalScroll(page, "the Settings page");
  });

  test("classification", async ({ page }) => {
    await openPage(page, "Classification");
    await expectNoAxeViolations(page, "the Classification page");
    await expectNoHorizontalScroll(page, "the Classification page");
  });
});

test("no row's buttons run off the edge of the screen", async ({ page }) => {
  await openInbox(page);
  const width = page.viewportSize()!.width;
  const groups = page.getByRole("group", { name: /^Actions for / });
  const count = await groups.count();
  expect(count).toBeGreaterThan(20);
  for (let i = 0; i < count; i++) {
    const box = (await groups.nth(i).boundingBox())!;
    expect(box.x).toBeGreaterThanOrEqual(0);
    expect(box.x + box.width).toBeLessThanOrEqual(width);
  }
});

test("the bulk bar stays in view while the inbox scrolls and fits the screen: at the bottom on a phone, under the navbar on a wide screen", async ({ page }, testInfo) => {
  await openInbox(page);
  await row(section(page, "Uncategorized"), LUNCH).getByRole("checkbox").check();
  const bar = page.getByRole("region", { name: "Bulk actions" });
  await expect(bar).toBeVisible();
  await page.mouse.wheel(0, 1500);
  await expect(bar).toBeInViewport({ ratio: 1 });
  const box = (await bar.boundingBox())!;
  expect(box.x).toBeGreaterThanOrEqual(0);
  expect(box.x + box.width).toBeLessThanOrEqual(page.viewportSize()!.width);
  const header = (await page.getByRole("banner").boundingBox())!;
  if (testInfo.project.name === "phone-390") expect(box.y).toBeGreaterThan(page.viewportSize()!.height / 2);
  else expect(box.y).toBeGreaterThanOrEqual(header.y + header.height - 1); // directly under the navbar, not over it
});

test("every control has a name a screen reader can say", async ({ page }) => {
  await openInbox(page);
  const unnamed = await page.evaluate(() => {
    const bad: string[] = [];
    for (const el of document.querySelectorAll("button, a[href], input, select, textarea, [role=button], [role=switch], [role=checkbox]")) {
      const name =
        el.getAttribute("aria-label") ?? el.getAttribute("aria-labelledby") ?? (el as HTMLElement).innerText?.trim() ?? (el as HTMLInputElement).labels?.[0]?.textContent ?? "";
      if (!name) bad.push(el.outerHTML.slice(0, 80));
    }
    return bad;
  });
  expect(unnamed).toEqual([]);
});
