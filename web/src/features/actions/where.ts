import type { Action } from "@/api/models";

/** Where an action shows, in words. */
export function whereText(visibility: Action["visibility"]): string {
  switch (visibility.type) {
    case "all":
      return "Everywhere";
    case "uncategorized":
      return "Uncategorized only";
    case "label_prefix":
      return `Labels starting with “${visibility.prefix}”`;
    case "ai":
      return "Sections of unconfirmed (?) labels";
    case "top_bar":
      return "The top bar";
  }
}

/** What each "what to pass" choice sends to Claude. */
export const INPUT_MODES: readonly { value: Action["input_mode"]; label: string; help: string }[] = [
  { value: "ref", label: "Reference only", help: "Claude gets only which thread it is and looks it up itself. The least text leaves the app." },
  { value: "last_message", label: "Last message", help: "Claude gets the text of the newest message. Good for most actions." },
  { value: "full_thread", label: "Full thread", help: "Claude gets every message. Use it when the earlier messages matter. It sends the most text." },
];
