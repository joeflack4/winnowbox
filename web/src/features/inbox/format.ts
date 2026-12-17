const timeFormat = new Intl.DateTimeFormat(undefined, { hour: "numeric", minute: "2-digit" });
const dayFormat = new Intl.DateTimeFormat(undefined, { month: "short", day: "numeric" });
const yearFormat = new Intl.DateTimeFormat(undefined, { month: "short", day: "numeric", year: "numeric" });

/** A short date for a row: the time today, "Dec 12" this year, else with the year. */
export function formatRowDate(iso: string, now: Date = new Date()): string {
  const date = new Date(iso);
  if (Number.isNaN(date.getTime())) return "";
  if (date.toDateString() === now.toDateString()) return timeFormat.format(date);
  return (date.getFullYear() === now.getFullYear() ? dayFormat : yearFormat).format(date);
}

/** "3:04 PM" or "Dec 12" for the last-synced tooltip. */
export function formatSyncedAt(iso: string | null): string {
  return iso ? formatRowDate(iso) : "never";
}

/** The sender as a row shows it: the name from `Name <address>`, or the address when there is no name. */
export function senderName(sender: string): string {
  const text = sender.trim();
  const match = /^(.*?)\s*<([^<>]*)>\s*$/.exec(text);
  if (!match) return text;
  const name = (match[1] ?? "").trim().replace(/^"(.*)"$/, "$1").trim();
  return name || (match[2] ?? "").trim() || text;
}

export interface SenderView {
  /** What the row shows. */
  text: string;
  /** The same with full addresses, for the tooltip and screen readers. */
  full: string;
}

/**
 * Whom a row shows. Someone else wrote last: their name. The owner wrote last: "You, Cara" (the newest other
 * sender), "To Cara" (nobody else wrote; the first recipient) or "You" (a note to self).
 */
export function senderView(thread: {
  sender: string;
  sender_kind?: "other" | "you_and" | "to" | "you";
  counterpart?: string | null;
}): SenderView {
  const other = thread.counterpart ?? "";
  const named = thread.sender_kind === "you_and" || thread.sender_kind === "to";
  if (thread.sender_kind === "you" || (named && !other)) return { text: "You", full: "You" };
  if (thread.sender_kind === "you_and") return { text: `You, ${senderName(other)}`, full: `You, ${other}` };
  if (thread.sender_kind === "to") return { text: `To ${senderName(other)}`, full: `To ${other}` };
  return { text: senderName(thread.sender), full: thread.sender };
}

const PRIORITY_PREFIX = "priority:";

export interface ChipView {
  text: string;
  tone: "danger" | "warn" | "neutral" | "info";
  title: string;
}

/** How a chip (a non-group label name) is drawn. Priorities lose their prefix and get a colour. */
export function chipView(name: string): ChipView {
  if (name.toLowerCase().startsWith(PRIORITY_PREFIX)) {
    const level = name.slice(PRIORITY_PREFIX.length);
    const tone = level === "very-high" || level === "high" ? "danger" : level === "mid-high" || level === "mid" ? "warn" : "neutral";
    return { text: level, tone, title: `Priority ${level.replace(/-/g, " ")}` };
  }
  return { text: name, tone: "info", title: `Label ${name}` };
}
