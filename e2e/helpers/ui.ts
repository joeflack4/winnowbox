// Locators and small flows, all by role and visible name (what the owner sees), never by CSS class.
import { randomUUID } from "node:crypto";
import { expect, type APIRequestContext, type Locator, type Page } from "@playwright/test";

const escape = (text: string) => text.replace(/[.*+?^${}()|[\]\\]/g, "\\$&");

/** Open the inbox and wait for the first sync of the page load to land. */
export async function openInbox(page: Page): Promise<void> {
  const synced = page.waitForResponse((r) => r.url().endsWith("/api/sync") && r.request().method() === "POST");
  await page.goto("/");
  await synced;
  await expect(page.getByRole("heading", { level: 2, name: /^Uncategorized/ })).toBeVisible();
  await expect(page.getByRole("button", { name: "Sync" })).toBeEnabled();
}

/** Open one of the other pages through the main navigation, as the owner would. */
export async function openPage(page: Page, name: "Inbox" | "Actions" | "Classification" | "Settings"): Promise<void> {
  await page.goto(name === "Inbox" ? "/" : `/${name.toLowerCase()}`);
  await expect(page.getByRole("navigation", { name: "Main" })).toBeVisible();
  if (name === "Inbox") await expect(page.getByRole("heading", { level: 2, name: /^Uncategorized/ })).toBeVisible();
  else await expect(page.getByRole("heading", { level: 1, name })).toBeVisible();
}

/**
 * A section of the inbox by its label: "Uncategorized", "news" or "?news". Base names never match an AI section,
 * and the other way round.
 */
export function section(page: Page, label: string): Locator {
  const name = label.startsWith("?")
    ? new RegExp(`^${escape(label)} AI, unconfirmed \\d+ emails?$`)
    : new RegExp(`^${escape(label)}( \\d+ emails?)$`);
  return page.getByRole("region", { name });
}

/** The row of an email inside a section (or the whole page), found by its subject. */
export function row(scope: Page | Locator, subject: string): Locator {
  const page = "goto" in scope ? scope : scope.page();
  return scope.getByRole("listitem").filter({ has: page.getByRole("checkbox", { name: `Select ${subject}`, exact: true }) });
}

/** A button in a row's action group. */
export function rowButton(rowLocator: Locator, name: string | RegExp): Locator {
  return rowLocator.getByRole("group", { name: /^Actions for / }).getByRole("button", { name, exact: typeof name === "string" });
}

/** The names of the buttons of a row's action group, in order. */
export async function buttonNames(rowLocator: Locator): Promise<string[]> {
  const buttons = rowLocator.getByRole("group", { name: /^Actions for / }).getByRole("button");
  await expect(buttons.first()).toBeVisible();
  return buttons.evaluateAll((all) => all.map((b) => b.getAttribute("aria-label") ?? b.textContent?.trim() ?? ""));
}

/** The subjects of the rows of a section, in order. */
export async function subjects(sectionLocator: Locator): Promise<string[]> {
  const boxes = sectionLocator.getByRole("checkbox", { name: /^Select / });
  await expect(boxes.first()).toBeVisible();
  return boxes.evaluateAll((all) => all.map((b) => (b.getAttribute("aria-label") ?? "").replace(/^Select /, "")));
}

/** The section titles in page order, such as ["Uncategorized", "Family", "finance", ...]. */
export async function sectionTitles(page: Page): Promise<string[]> {
  const heads = page.getByRole("heading", { level: 2 });
  await expect(heads.first()).toBeVisible();
  const texts = await heads.allInnerTexts();
  return texts.map((t) => t.replace(/\s+/g, " ").replace(/ AI, unconfirmed.*$/, "").replace(/ \d+( emails?)?$/, "").trim());
}

/** The toast region's text. */
export function toasts(page: Page): Locator {
  return page.getByRole("region", { name: /Notifications/ });
}

/** The signed-in owner's own API view, for setup and for checking what the server holds. */
export async function serverInbox(api: APIRequestContext): Promise<{
  sections: { key: string; kind: string; title: string; thread_ids: string[] }[];
  threads: Record<string, { id: string; subject: string; label_ids: string[]; organize_stage: string; organize_text?: string }>;
  labels: { id: string; name: string }[];
}> {
  const response = await api.get("/api/inbox");
  return response.json();
}

/** The checkbox of a row. */
export function checkbox(rowLocator: Locator): Locator {
  return rowLocator.getByRole("checkbox");
}

/** Expand a row's thread and return the thread panel. */
export async function openThread(page: Page, rowLocator: Locator, subject: string): Promise<Locator> {
  await rowLocator.getByRole("button", { name: subject, exact: true }).click();
  const panel = rowLocator.getByRole("region", { name: new RegExp(`^Thread: ${escape(subject || "(no subject)")}`) });
  await expect(panel.getByRole("list", { name: "Messages, oldest first" })).toBeVisible();
  return panel;
}

/**
 * A second client changing the mailbox through the app's own API while the page stays as it was (for "changed in
 * Gmail meanwhile" cases). The owner's session and CSRF token are used, like the page itself does.
 */
export async function apiChange(page: Page, path: string, body: unknown): Promise<{ status: number; json: any }> {
  const { csrf_token } = (await (await page.request.get("/api/session")).json()) as { csrf_token: string };
  const origin = new URL(page.url()).origin;
  const response = await page.request.post(path, {
    data: body,
    headers: { "X-CSRF-Token": csrf_token, "Idempotency-Key": randomUUID(), Origin: origin },
  });
  return { status: response.status(), json: await response.json().catch(() => null) };
}

/** Label IDs by name, as the server knows them. */
export async function labelIds(page: Page): Promise<Record<string, string>> {
  const labels = (await (await page.request.get("/api/labels")).json()) as { id: string; name: string }[];
  return Object.fromEntries(labels.map((l) => [l.name, l.id]));
}

/** The subjects of every row on the page, once per section copy. */
export async function allSubjectsBySection(page: Page): Promise<Record<string, string[]>> {
  const out: Record<string, string[]> = {};
  const regions = page.getByRole("region").filter({ has: page.getByRole("heading", { level: 2 }) });
  const count = await regions.count();
  for (let i = 0; i < count; i++) {
    const region = regions.nth(i);
    const title = (await region.getByRole("heading", { level: 2 }).innerText()).replace(/\s+/g, " ");
    const names = await region.getByRole("checkbox", { name: /^Select / }).evaluateAll((all) => all.map((b) => (b.getAttribute("aria-label") ?? "").replace(/^Select /, "")));
    out[title.replace(/ AI, unconfirmed/, "").replace(/ \d+ emails?$/, "").replace(/ \d+$/, "")] = names;
  }
  return out;
}
