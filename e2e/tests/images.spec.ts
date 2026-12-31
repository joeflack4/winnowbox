// Ticket 113: pictures from elsewhere are not asked for until the person says so. Privacy, so seen end to end:
// the demo email's remote pictures are served by the local stand-in, which records every request it gets.
import type { APIRequestContext, Page } from "@playwright/test";
import { expect, test } from "../helpers/app";
import { openInbox, openThread, row, section } from "../helpers/ui";

const STANDIN = `http://127.0.0.1:${process.env.E2E_GOOGLE_PORT}`;
const SUBJECT = "Receipt for order 5521";

/** The tests' own script (it listens for policy violations) is kept out of the message's frame, as any script is. */
const FRAME_REFUSED_SCRIPT = /Blocked script execution in 'about:srcdoc'/;

const asked = async (request: APIRequestContext) => (await (await request.get(`${STANDIN}/test/pictures`)).json()) as Record<string, string>[];

async function openDemoEmail(page: Page) {
  const panel = await openThread(page, row(section(page, "receipts"), SUBJECT), SUBJECT);
  const frame = panel.locator('iframe[title^="Formatted message"]');
  await expect(frame).toBeVisible();
  return { panel, frame, mail: frame.contentFrame() };
}

/** Pictures in the frame that have really loaded. */
const loaded = (mail: ReturnType<Page["frameLocator"]>) =>
  mail.locator("img").evaluateAll((all) => all.filter((img) => (img as HTMLImageElement).naturalWidth > 0).length).catch(() => -1); // -1: the frame is being replaced

test("remote images make no request until Show images, and can always be shown for a sender", async ({ page, request, allowConsole }) => {
  allowConsole(FRAME_REFUSED_SCRIPT);
  allowConsole(/status of 404.*\/api\/mail-image/); // the kept copy asking after "Stop"
  await request.post(`${STANDIN}/test/pictures/clear`);
  const outside: string[] = [];
  page.on("request", (r) => {
    if (!r.url().startsWith("http://127.0.0.1:") && !r.url().startsWith("data:") && !r.url().startsWith("about:")) outside.push(r.url());
  });
  await openInbox(page);
  let { panel, mail } = await openDemoEmail(page);

  // the picture inside the email shows; the two from elsewhere are not asked for, by the browser or the server
  await expect.poll(() => loaded(mail)).toBe(1);
  await expect(panel).toContainText("Images from elsewhere are hidden");
  expect(await asked(request)).toEqual([]);
  expect(await mail.locator("body").innerHTML()).not.toContain("tracker.example.com");

  await panel.getByRole("button", { name: "Show images" }).click();
  await expect.poll(() => loaded(mail)).toBe(3);
  const seen = await asked(request);
  expect(seen.map((s) => s.path).sort()).toEqual(["/banner.png", "/p.gif"]);
  for (const headers of seen) {
    expect(headers.cookie).toBeUndefined();
    expect(headers.referer).toBeUndefined();
    expect(headers["user-agent"]).toBe("Winnowbox-image-proxy");
  }

  // always, then stop in a second tab: the copy the first tab kept in memory loads nothing from elsewhere
  await panel.getByRole("button", { name: /^Always show images from / }).click();
  await expect(panel).toContainText("are always shown");
  await page.reload();
  ({ panel, mail } = await openDemoEmail(page));
  await expect.poll(() => loaded(mail)).toBe(3);
  const kept = (await mail.locator("img").nth(1).getAttribute("src"))!;
  await panel.getByRole("button", { name: "Close thread" }).click();
  const other = await page.context().newPage();
  await openInbox(other);
  const second = await openDemoEmail(other);
  await second.panel.getByRole("button", { name: "Stop always showing" }).click();
  await expect(second.panel.getByRole("button", { name: "Show images" })).toBeVisible();
  await other.close();
  await request.post(`${STANDIN}/test/pictures/clear`);
  ({ panel, mail } = await openDemoEmail(page));
  await expect(panel.getByRole("button", { name: "Show images" })).toBeVisible();
  expect((await page.request.get(kept)).status()).toBe(404);
  expect(await asked(request)).toEqual([]);
  await page.reload();
  ({ panel, mail } = await openDemoEmail(page));
  await expect(panel.getByRole("button", { name: "Show images" })).toBeVisible();
  await expect.poll(() => loaded(mail)).toBe(1);
  expect(outside).toEqual([]);
});

test("the image proxy takes only addresses the server made, from somebody signed in", async ({ page, request, allowConsole }) => {
  allowConsole(FRAME_REFUSED_SCRIPT);
  await openInbox(page);
  const { panel, mail } = await openDemoEmail(page);
  await panel.getByRole("button", { name: "Show images" }).click();
  await expect.poll(() => loaded(mail)).toBe(3);
  const src = (await mail.locator("img").nth(1).getAttribute("src"))!;
  expect(src).toMatch(/^\/api\/mail-image\?t=/);
  expect(src).not.toContain("example");
  const ok = await page.request.get(src);
  expect(ok.headers()["content-type"]).toBe("image/png");
  expect(ok.headers()["x-content-type-options"]).toBe("nosniff");
  expect((await request.get(src)).status()).toBe(401); // no session
  expect((await page.request.get(`${src.slice(0, -4)}AAAA`)).status()).toBe(404); // changed
  expect((await page.request.get("/api/mail-image?t=aHR0cDovL2V4YW1wbGUuY29t")).status()).toBe(404); // made up
});

test("an email cannot make its frame so tall that the buttons under it are out of reach", async ({ page, allowConsole }) => {
  allowConsole(FRAME_REFUSED_SCRIPT);
  // past the server's own cleaning, to try the page's limit: a height that follows the frame's, and a huge one
  await page.route("**/api/threads/t19", async (route) => {
    const response = await route.fetch();
    const detail = await response.json();
    detail.messages[0].formatted.html = '<div style="height: 300vh">tall</div><div style="height: 900000px">taller</div>';
    await route.fulfill({ response, json: detail });
  });
  await openInbox(page);
  const { panel, frame } = await openDemoEmail(page);
  await expect.poll(async () => (await frame.boundingBox())?.height).toBe(2400);
  await panel.getByRole("button", { name: "Show plain text" }).click();
  await expect(panel).toContainText("Total: 42.00 USD.");
});

test("a newsletter with many pictures loads them all, a few at a time, asking again when refused", async ({ page, allowConsole }) => {
  allowConsole(FRAME_REFUSED_SCRIPT);
  allowConsole(/status of 429.*\/api\/mail-image/); // the refusal staged below
  await page.route("**/api/threads/t19", async (route) => {
    const response = await route.fetch();
    const detail = await response.json();
    const picture = /<img[^>]*src="\/api\/mail-image[^>]*>/.exec(detail.messages[0].formatted.html)![0];
    detail.messages[0].formatted.html = picture.repeat(40);
    await route.fulfill({ response, json: detail });
  });
  let now = 0;
  let most = 0;
  let refused = false;
  await page.route("**/api/mail-image**", async (route) => {
    most = Math.max(most, ++now);
    await new Promise((done) => setTimeout(done, 30));
    now -= 1;
    if (refused) return route.continue();
    refused = true;
    await route.fulfill({ status: 429 });
  });
  await openInbox(page);
  const { mail } = await openDemoEmail(page);
  await expect.poll(() => loaded(mail), { timeout: 15_000 }).toBe(40);
  expect(most).toBeLessThanOrEqual(4);
});
