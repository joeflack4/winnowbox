import type { components } from "@/api/types";

type Entry = components["schemas"]["AnswerEntry"];

/** Text of an iCalendar property: nothing in it can start another line or property (RFC 5545 3.3.11). */
const escape = (value: string) => value.replace(/[\\;,]/g, "\\$&").replace(/\r\n|\r|\n/g, "\\n");
const compact = (value: string) => value.replace(/[-:]/g, "");

/** One entry as a calendar file, for the person to open in their own calendar. Times are local ("floating"). */
export function calendarFile(entry: Entry, uid: string, now = new Date()): string {
  const day = compact(entry.date);
  return [
    "BEGIN:VCALENDAR",
    "VERSION:2.0",
    "PRODID:-//Winnowbox//Skills//EN",
    "BEGIN:VEVENT",
    `UID:${escape(uid)}`,
    `DTSTAMP:${compact(now.toISOString()).slice(0, 15)}Z`,
    entry.time ? `DTSTART:${day}T${compact(entry.time)}00` : `DTSTART;VALUE=DATE:${day}`,
    `SUMMARY:${escape(entry.title)}`,
    ...(entry.location ? [`LOCATION:${escape(entry.location)}`] : []),
    `DESCRIPTION:${escape(`From the email: ${entry.quote}`)}`,
    "END:VEVENT",
    "END:VCALENDAR",
    "",
  ].join("\r\n");
}
