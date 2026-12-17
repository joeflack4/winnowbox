import type { ReactNode } from "react";

/** A candidate link: http or https, up to the next space or bracket. */
const URL_PATTERN = /\bhttps?:\/\/[^\s<>"']+/gi;
const TRAILING = /[.,;:!?'"]+$/;

/** Cut punctuation that belongs to the sentence, not the address (a closing bracket only if unbalanced). */
function trimUrl(raw: string): string {
  let url = raw;
  for (;;) {
    const before = url;
    url = url.replace(TRAILING, "");
    for (const [open, close] of [["(", ")"], ["[", "]"], ["{", "}"]] as const) {
      if (url.endsWith(close) && url.split(close).length > url.split(open).length) url = url.slice(0, -1);
    }
    if (url === before) return url;
  }
}

/** True for an address the browser would open as a web page. Nothing else is ever made clickable. */
export function isWebUrl(candidate: string): boolean {
  try {
    const parsed = new URL(candidate);
    return (parsed.protocol === "http:" || parsed.protocol === "https:") && parsed.hostname.length > 0;
  } catch {
    return false;
  }
}

/**
 * Email text as React nodes (guide 11.4): plain text nodes, with http and https addresses as links.
 * The link text is the full address, so the owner sees where it goes. Everything else, including
 * `mailto:`, `javascript:` and anything HTML-like, stays plain text. Nothing here renders HTML.
 */
export function linkifyText(text: string): ReactNode[] {
  const nodes: ReactNode[] = [];
  let last = 0;
  for (const match of text.matchAll(URL_PATTERN)) {
    const start = match.index;
    const url = trimUrl(match[0]);
    if (!isWebUrl(url)) continue;
    if (start > last) nodes.push(text.slice(last, start));
    nodes.push(
      <a
        key={start}
        href={url}
        target="_blank"
        rel="noopener noreferrer"
        className="break-all text-info underline decoration-info/40 underline-offset-2 hover:decoration-info"
      >
        {url}
      </a>,
    );
    last = start + url.length;
  }
  if (last < text.length) nodes.push(text.slice(last));
  return nodes;
}

/** A block of email text: line breaks kept, links clickable. */
export function LinkedText({ text, className }: { text: string; className?: string }) {
  return <div className={className ?? "text-sm leading-relaxed break-words whitespace-pre-wrap text-text"}>{linkifyText(text)}</div>;
}
