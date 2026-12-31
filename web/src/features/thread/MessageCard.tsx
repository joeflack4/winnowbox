import { ChevronDown, ChevronRight, Forward, Paperclip } from "lucide-react";
import { useId, useState } from "react";
import type { ThreadMessage } from "@/api/models";
import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import { cn } from "@/lib/cn";
import { FormattedMessage } from "./FormattedMessage";
import { LinkedText } from "./linkify";

const dateFormat = new Intl.DateTimeFormat(undefined, { year: "numeric", month: "short", day: "numeric", hour: "numeric", minute: "2-digit" });

/** "Dec 14, 2026, 3:30 PM", or the raw text if the date cannot be read. */
export function formatMessageDate(iso: string): string {
  const date = new Date(iso);
  return Number.isNaN(date.getTime()) ? iso : dateFormat.format(date);
}

/** The first words of a message, on one line, for a collapsed card. */
export function snippet(text: string, max = 90): string {
  const flat = text.replace(/\s+/g, " ").trim();
  return flat.length > max ? `${flat.slice(0, max - 1)}…` : flat || "(no text)";
}

/** "180 KB", "2.4 MB": how big a file is. */
export function formatBytes(bytes: number): string {
  if (bytes < 1024) return `${bytes} B`;
  if (bytes < 1024 * 1024) return `${Math.round(bytes / 1024)} KB`;
  return `${(bytes / 1024 / 1024).toFixed(1)} MB`;
}

export interface MessageCardProps {
  message: ThreadMessage;
  /** Whether the full card shows. Collapsed cards are one line that opens on click. */
  expanded: boolean;
  /** Present when the card can be collapsed again (older messages of a long thread). */
  onToggle?: () => void;
  /** Start a forward of this message. */
  onForward: (messageId: string) => void;
  forwardDisabled?: boolean;
  /** "Message 2 of 5": shown on each card so separate replies are easy to tell apart. */
  position?: { index: number; total: number };
}

/** One message (guide 9.3): sender, date, plain text with links, quoted history folded. Text nodes only. */
export function MessageCard({ message, expanded, onToggle, onForward, forwardDisabled, position }: MessageCardProps) {
  const [showQuoted, setShowQuoted] = useState(false);
  const quotedId = useId();
  const [asText, setAsText] = useState(false);
  const sender = message.from.trim() || "(unknown sender)";
  const formatted = asText ? null : message.formatted;

  if (!expanded) {
    return (
      <li data-testid={`message-${message.id}`}>
        <button
          type="button"
          aria-expanded={false}
          aria-label={`Show message from ${sender}, ${formatMessageDate(message.date)}`}
          onClick={onToggle}
          className="flex w-full items-center min-h-11 gap-2 rounded-lg border border-border/70 bg-surface px-3 py-1.5 text-left text-xs transition-colors hover:bg-surface-2"
        >
          <ChevronRight aria-hidden className="size-3.5 shrink-0 text-muted" />
          {position ? <span className="shrink-0 text-muted tabular-nums">{position.index}/{position.total}</span> : null}
          <span className="max-w-[40%] shrink-0 truncate font-medium text-text">{message.from_owner ? "You" : sender}</span>
          <span className="min-w-0 flex-1 truncate text-muted">{snippet(message.text)}</span>
          <time dateTime={message.date} className="hidden shrink-0 text-muted tabular-nums sm:inline">
            {formatMessageDate(message.date)}
          </time>
        </button>
      </li>
    );
  }

  return (
    <li data-testid={`message-${message.id}`}>
      <article
        aria-label={`Message from ${sender}`}
        className={cn("rounded-xl border border-border bg-surface px-3.5 py-3 shadow-sm", message.from_owner && "border-accent/25 bg-accent/[0.04]")}
      >
        <header className="flex flex-wrap items-start gap-x-3 gap-y-1">
          <div className="min-w-0 flex-1">
            {position && position.total > 1 ? (
              <p className="mb-0.5 text-[0.6875rem] font-medium tracking-wide text-muted uppercase">
                Message {position.index} of {position.total}
              </p>
            ) : null}
            <p className="flex min-w-0 flex-wrap items-center gap-2 text-sm">
              <span className="font-medium break-words text-text">{sender}</span>
              {message.from_owner ? <Badge tone="accent">You</Badge> : null}
            </p>
            <p className="mt-0.5 text-xs break-words text-muted">
              to {message.to.length > 0 ? message.to.join(", ") : "(nobody listed)"}
              {message.cc.length > 0 ? <> · cc {message.cc.join(", ")}</> : null}
            </p>
          </div>
          <time dateTime={message.date} className="shrink-0 text-xs text-muted tabular-nums">
            {formatMessageDate(message.date)}
          </time>
        </header>
        <div className="mt-2.5">
          {message.formatted_skipped ? (
            <p className="mb-1.5 text-xs text-muted">This email is too large or complicated to format, so here is its text.</p>
          ) : null}
          {formatted ? (
            <FormattedMessage messageId={message.id} initial={formatted} title={`Formatted message from ${sender}`} />
          ) : message.text.trim() ? (
            <LinkedText text={message.text} />
          ) : (
            <p className="text-sm text-muted italic">(no text)</p>
          )}
        </div>
        {message.attachments.length > 0 ? (
          <ul aria-label="Attachments" className="mt-2.5 flex list-none flex-wrap gap-1.5 p-0">
            {message.attachments.map((file, index) => (
              <li key={index} className="flex max-w-full items-center gap-1.5 rounded-lg border border-border px-2 py-1 text-xs">
                <Paperclip aria-hidden className="size-3.5 shrink-0 text-muted" />
                <span className="truncate text-text">{file.name}</span>
                <span className="shrink-0 text-muted tabular-nums">{formatBytes(file.size)}</span>
              </li>
            ))}
          </ul>
        ) : null}
        {!formatted && message.quoted_text.trim() ? (
          <div className="mt-2">
            <button
              type="button"
              aria-expanded={showQuoted}
              aria-controls={showQuoted ? quotedId : undefined}
              onClick={() => setShowQuoted((value) => !value)}
              className="inline-flex items-center gap-1 rounded-md px-1.5 py-0.5 text-xs text-muted hover:bg-surface-3 hover:text-text"
            >
              <ChevronDown aria-hidden className={cn("size-3.5 transition-transform", !showQuoted && "-rotate-90")} />
              {showQuoted ? "Hide quoted text" : "Show quoted text"}
            </button>
            {showQuoted ? (
              <div id={quotedId} className="mt-1.5 border-l-2 border-border-strong pl-3">
                <LinkedText text={message.quoted_text} className="text-sm leading-relaxed break-words whitespace-pre-wrap text-muted" />
              </div>
            ) : null}
          </div>
        ) : null}
        <div className="mt-2.5 flex flex-wrap items-center gap-1.5">
          {message.formatted ? (
            <Button size="sm" variant="ghost" onClick={() => setAsText((value) => !value)}>
              {asText ? "Show formatted" : "Show plain text"}
            </Button>
          ) : null}
          <Button size="sm" variant="ghost" disabled={forwardDisabled} aria-label={`Forward this message from ${sender}`} onClick={() => onForward(message.id)}>
            <Forward aria-hidden className="size-3.5" />
            Forward this message
          </Button>
          {onToggle ? (
            <Button size="sm" variant="ghost" onClick={onToggle} aria-expanded aria-label={`Collapse message from ${sender}`}>
              Collapse
            </Button>
          ) : null}
        </div>
      </article>
    </li>
  );
}
