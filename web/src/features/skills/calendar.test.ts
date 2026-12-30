import { expect, test } from "vitest";
import { calendarFile } from "./calendar";

test("text from an email cannot add lines or properties to the calendar file", () => {
  const file = calendarFile(
    { thread_id: "t", title: "Lunch\r\nATTENDEE:mailto:x@example.com", date: "2027-01-14", time: "12:30", quote: "a; b, c\nd" },
    "uid-1",
  );
  expect(file.split("\r\n").filter((line) => line.startsWith("ATTENDEE"))).toEqual([]);
  expect(file).toContain("DTSTART:20270114T123000\r\n");
  expect(file).toContain("DESCRIPTION:From the email: a\\; b\\, c\\nd\r\n");
});
