import { CalendarPlus, Copy } from "lucide-react";
import type { components } from "@/api/types";
import { Button } from "@/components/ui/button";
import { calendarFile } from "./calendar";

export type SkillAnswer = components["schemas"]["SkillAnswer"];
type Entry = components["schemas"]["AnswerEntry"];

function save(entry: Entry, uid: string) {
  const url = URL.createObjectURL(new Blob([calendarFile(entry, uid)], { type: "text/calendar" }));
  const link = document.createElement("a");
  link.href = url;
  link.download = `${entry.date}.ics`;
  link.click();
  URL.revokeObjectURL(url);
}

async function copy(text: string) {
  try {
    await navigator.clipboard.writeText(text);
  } catch {
    // Clipboard blocked: the text is on screen and can be selected.
  }
}

export const EXAMPLE_NOTE = "Example answer. No AI read these emails.";
export const NOT_KEPT = "Winnowbox doesn't save this answer. Copy what you need before you leave the page.";

/** A library skill's answer. Everything in it is shown as plain text: nothing from an email becomes a link. */
export function SkillAnswerView({ answer, subjects }: { answer: SkillAnswer; subjects: ReadonlyMap<string, string> }) {
  const about = (id: string) => subjects.get(id) ?? "An email";
  const flagged = answer.flagged_thread_ids;
  const without = answer.no_example_thread_ids ?? [];
  const unchecked = answer.unchecked_thread_ids ?? [];
  const cut = answer.cut_thread_ids ?? [];
  const leftOut = answer.left_out_thread_ids ?? [];
  const unanswered = answer.unanswered_thread_ids ?? [];
  // An example with nothing for these emails has found nothing out: don't say "Nothing found".
  const nothing = without.length > 0 || unanswered.length > 0 ? null : <p className="text-muted">Nothing found.</p>;
  return (
    <div className="space-y-2 text-sm" data-testid="skill-answer">
      {flagged.length > 0 ? (
        <p role="alert" className="rounded-xl border border-warn/30 bg-warn/10 p-3 text-text">
          {flagged.map(about).join(", ")}: seems to give instructions to an AI. Check this answer against the email.
        </p>
      ) : null}
      {answer.example ? (
        <p className="font-medium text-text">{EXAMPLE_NOTE}</p>
      ) : (
        <p className="text-xs text-muted">
          {answer.read} {answer.read === 1 ? "email" : "emails"} read. An AI can miss or misread things.
        </p>
      )}
      {leftOut.length > 0 ? (
        <p role="alert" className="text-text">
          Left out because an email here seems to give instructions to an AI: {leftOut.map(about).join(", ")}. Run the skill on it by itself.
        </p>
      ) : null}
      {without.length > 0 ? <p className="text-muted">There is no example answer for: {without.map(about).join(", ")}.</p> : null}
      {answer.more_entries ? (
        <p role="alert" className="text-text">
          Only the first 50 dates are shown. The AI found {answer.more_entries} more: run the skill on fewer emails to see them.
        </p>
      ) : null}
      {unanswered.length > 0 ? (
        <p role="alert" className="text-text">
          No answer for this one: {unanswered.map(about).join(", ")}. Run the skill on it by itself.
        </p>
      ) : null}
      {unchecked.length > 0 ? <p className="text-muted">Not checked for instructions: {unchecked.map(about).join(", ")}.</p> : null}
      {cut.length > 0 ? <p className="text-muted">Too long to hand over whole, so only the start was used: {cut.map(about).join(", ")}.</p> : null}
      {answer.type === "text" ? <p className="whitespace-pre-wrap text-text">{answer.text}</p> : null}
      {answer.type === "list" ? (
        answer.items?.length ? (
          <ul className="space-y-2">
            {answer.items.map((item, index) => (
              <li key={index} className="rounded-lg border border-border p-2">
                <span className="block text-text">{item.text}</span>
                <span className="block text-xs text-muted">
                  {about(item.thread_id)}
                  {item.due ? ` · Due: ${item.due}` : ""}
                  {item.unsure ? " · Not sure about this one" : ""}
                </span>
              </li>
            ))}
          </ul>
        ) : (
          nothing
        )
      ) : null}
      {answer.type === "calendar" ? (
        answer.entries?.length ? (
          <ul className="space-y-2">
            {answer.entries.map((entry, index) => (
              <li key={index} className="space-y-1 rounded-lg border border-border p-2">
                <span className="block font-medium text-text">{entry.title}</span>
                <span className="block text-text">
                  {entry.date}
                  {entry.time ? ` at ${entry.time}` : ""}
                  {entry.location ? `, ${entry.location}` : ""}
                </span>
                <q className="block text-xs text-muted">{entry.quote}</q>
                <Button size="sm" onClick={() => save(entry, `${entry.thread_id}-${index}@winnowbox`)}>
                  <CalendarPlus aria-hidden className="size-4" />
                  Calendar file
                </Button>
              </li>
            ))}
          </ul>
        ) : (
          nothing
        )
      ) : null}
      {answer.type === "table" && answer.rows?.length ? (
        <div className="overflow-x-auto">
          <table className="w-full border-collapse text-left text-xs">
            <thead>
              <tr>
                {answer.columns?.map((column, index) => (
                  <th key={index} scope="col" className="border border-border p-1.5 font-medium text-muted">
                    {column}
                  </th>
                ))}
              </tr>
            </thead>
            <tbody>
              {answer.rows?.map((row, index) => (
                <tr key={index}>
                  {row.cells.map((cell, at) => (
                    <td key={at} className="border border-border p-1.5 align-top text-text">
                      {cell}
                    </td>
                  ))}
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      ) : null}
      {answer.type === "reply_draft" && !without.includes(answer.thread_id ?? "") ? (
        <div className="space-y-2">
          <p className="rounded-lg border border-border p-2 whitespace-pre-wrap text-text">{answer.body}</p>
          <p className="text-xs text-muted">A draft for you to check. Nothing has been sent.</p>
          <Button size="sm" onClick={() => void copy(answer.body ?? "")}>
            <Copy aria-hidden className="size-4" />
            Copy draft
          </Button>
        </div>
      ) : null}
    </div>
  );
}

/** The subjects of a run's emails by ID, to name the email each line is about. */
export function subjectsOf(run: { thread_ids: string[]; thread_subjects?: (string | null)[] }): Map<string, string> {
  return new Map(run.thread_ids.flatMap((id, index) => (run.thread_subjects?.[index] ? [[id, run.thread_subjects[index]] as const] : [])));
}
