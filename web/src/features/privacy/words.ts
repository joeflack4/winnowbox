import type { AiHosted } from "@/api/models";

const MICRO = 1_000_000;

/** Millionths of a dollar as money. Small amounts keep the digits that say something. */
export function dollars(micro: number): string {
  if (micro === 0) return "$0";
  const value = micro / MICRO;
  if (value < 0.0001) return "less than $0.0001";
  return `$${value.toFixed(value < 0.01 ? 4 : 2)}`;
}

/** "about 37,000": two digits are as much as an estimate can say. */
export function about(n: number): string {
  if (n < 100) return String(n);
  const step = 10 ** (Math.floor(Math.log10(n)) - 1);
  return (Math.floor(n / step) * step).toLocaleString("en-US");
}

const list = (names: string[]) => names.join(" and on to ");

/** Which AI reads this person's email now, and who receives the text. */
export function readerWords(view: AiHosted): { who: string; receives: string } {
  const owner = view.mail === "owner";
  const claude = owner ? " Your own skills also go to Anthropic (Claude) when you run them, and so does Classify unless you moved it to another AI." : "";
  switch (view.reader) {
    case "own":
      return { who: "Your own AI account.", receives: `The emails your skills and Fresh Start use go through Winnowbox's server to ${list(view.recipients)}.${claude}` };
    case "local":
      return { who: "An AI on your computer.", receives: `No outside AI company gets your email, unless the program on your computer passes it on.${claude}` };
    case "hosted":
      return { who: "Winnowbox's hosted AI.", receives: `The emails you use it on go through Winnowbox's server to ${list(view.recipients)}.${claude}` };
    case "deployment":
      return {
        who: "Winnowbox's own AI, as the owner set it up.",
        receives: `Gallery skills and Fresh Start, when they are on, send the emails they use to ${list(view.recipients)}.${claude}`,
      };
    case "built_in":
      return { who: "No outside AI.", receives: `Fresh Start uses simple built-in rules on Winnowbox's own server, and nothing is sent to an AI company.${claude}` };
    default:
      return {
        who: "No AI reads your email.",
        receives:
          view.mail === "connected_off"
            ? "AI is switched off for connected Gmail on this Winnowbox."
            : owner
              ? `Gallery skills and Fresh Start have no AI here.${claude}`
              : "Nothing is sent to any AI.",
      };
  }
}
