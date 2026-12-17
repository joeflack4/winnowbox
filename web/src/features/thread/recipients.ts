/** Recipient parsing and validation for the reply box (limits from the API: 20 each, 3 to 320 characters). */

export const MAX_RECIPIENTS = 20;
const MAX_ADDRESS_LENGTH = 320;

const ADDRESS = /^[^\s@<>(),;:"[\]\\]+@[^\s@<>(),;:"[\]\\]+\.[^\s@<>(),;:"[\]\\]+$/;

export interface ParsedAddresses {
  valid: string[];
  invalid: string[];
}

export function isValidAddress(address: string): boolean {
  return address.length >= 3 && address.length <= MAX_ADDRESS_LENGTH && ADDRESS.test(address) && !address.includes("..");
}

/**
 * Split pasted or typed text into addresses. Separators are commas, semicolons, new lines and
 * spaces; `Name <a@example.com>` gives `a@example.com`. Repeats (ignoring case) are dropped.
 */
export function parseAddresses(input: string): ParsedAddresses {
  const result: ParsedAddresses = { valid: [], invalid: [] };
  const seen = new Set<string>();
  const parts: string[] = [];
  for (const piece of input.split(/[,;\n\r]+/)) {
    const angle = /<([^<>]*)>/.exec(piece);
    if (angle) parts.push((angle[1] ?? "").trim());
    else parts.push(...piece.split(/\s+/));
  }
  for (const raw of parts) {
    const part = raw.trim().replace(/^"+|"+$/g, "");
    if (!part) continue;
    const key = part.toLowerCase();
    if (seen.has(key)) continue;
    seen.add(key);
    (isValidAddress(part) ? result.valid : result.invalid).push(part);
  }
  return result;
}
