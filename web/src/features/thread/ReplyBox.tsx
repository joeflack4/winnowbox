import { CircleAlert, CircleCheck, Send, TriangleAlert } from "lucide-react";
import { useEffect, useId, useImperativeHandle, useRef, useState, type Ref } from "react";
import { ApiError } from "@/api/client";
import type { ThreadDetail } from "@/api/models";
import { errorMessage, useSendForward, useSendReply } from "@/api/mutations";
import { Button } from "@/components/ui/button";
import { Textarea } from "@/components/ui/input";
import type { ThreadFocus } from "@/features/inbox/slots";
import { cn } from "@/lib/cn";
import { getDraft, hasUnsentText, saveDraft, type Draft, type ModeDraft, type ReplyMode } from "./drafts";
import { formatMessageDate } from "./MessageCard";
import { RecipientField, type RecipientFieldHandle } from "./RecipientField";

export interface ReplyBoxHandle {
  /** Switch to forward for this message and put the cursor in To. */
  forwardMessage: (messageId: string) => void;
  /** The text of the draft, for tests and for the panel's close note. */
  hasUnsent: () => boolean;
}

export interface ReplyBoxProps {
  detail: ThreadDetail;
  focus: ThreadFocus | null;
  /** Reload the thread (after an unknown send, the owner checks). */
  onReload: () => void;
  ref?: Ref<ReplyBoxHandle>;
}

type Outcome =
  | { kind: "sent" }
  | { kind: "unknown" }
  | { kind: "error"; text: string }
  | null;

const emptyMode = (): ModeDraft => ({ to: [], cc: [], text: "" });

function freshDraft(detail: ThreadDetail, mode: ReplyMode = "reply"): Draft {
  return {
    mode,
    forwardMessageId: null,
    reply: { to: [...detail.reply_defaults.to], cc: [...detail.reply_defaults.cc], text: "" },
    forward: emptyMode(),
  };
}

/** Why a send failed, in words that say whether to try again. The draft is always kept. */
export function sendFailureText(error: unknown): string {
  if (error instanceof ApiError) {
    if (error.code === "duplicate_send") {
      return "This exact message (same thread, recipients and text) was already sent in the last minute, so it was not sent again. Check the thread. To send it anyway, change the text a little.";
    }
    if (error.code === "idempotency_in_flight") {
      return "Your first click is still being processed. Wait a moment, reload the thread to check, and only then send again.";
    }
    if (error.code === "network") {
      return "Couldn't reach the server, so we can't tell whether the message went out. Your draft is kept. Reload the thread and check before sending again.";
    }
    if (error.code === "gmail_unavailable") return "Gmail couldn't be reached, so nothing was sent. Your draft is kept. Try again in a moment.";
  }
  return `${errorMessage(error)} Your draft is kept.`;
}

/** The reply box (guide 9.3): To and Cc chips, a plain textarea, Send, and a Forward switch. */
export function ReplyBox({ detail, focus, onReload, ref }: ReplyBoxProps) {
  const threadId = detail.id;
  const [draft, setDraft] = useState<Draft>(() => getDraft(threadId) ?? freshDraft(detail));
  const [restored] = useState(() => hasUnsentText(threadId));
  const [outcome, setOutcome] = useState<Outcome>(null);
  const [errors, setErrors] = useState<{ to?: string; text?: string }>({});
  const [appliedNonce, setAppliedNonce] = useState<number | null>(null);
  const toRef = useRef<RecipientFieldHandle>(null);
  const ccRef = useRef<RecipientFieldHandle>(null);
  const textRef = useRef<HTMLTextAreaElement>(null);
  const busy = useRef(false);
  const textId = useId();
  const textErrorId = useId();
  const forwardNoteId = useId();
  const reply = useSendReply(threadId);
  const forward = useSendForward(threadId);
  const sending = reply.isPending || forward.isPending;

  // A Reply or Forward click on the row asks for the mode, once per click (the nonce changes each time).
  if (focus && focus.nonce !== appliedNonce) {
    setAppliedNonce(focus.nonce);
    setDraft((current) => ({ ...current, mode: focus.target }));
  }
  const wantNonce = focus?.nonce;
  const wantTarget = focus?.target;
  useEffect(() => {
    if (wantNonce === undefined) return;
    if (wantTarget === "forward") toRef.current?.focus();
    else textRef.current?.focus();
  }, [wantNonce, wantTarget]);

  useEffect(() => saveDraft(threadId, draft), [threadId, draft]);

  const messages = detail.messages;
  const mode = draft.mode;
  const current = draft[mode];
  const forwardId = draft.forwardMessageId && messages.some((m) => m.id === draft.forwardMessageId) ? draft.forwardMessageId : (messages.at(-1)?.id ?? "");

  const edit = (patch: Partial<ModeDraft>) => {
    setOutcome((previous) => (previous?.kind === "sent" ? null : previous));
    setErrors({});
    setDraft((previous) => ({ ...previous, [previous.mode]: { ...previous[previous.mode], ...patch } }));
  };

  useImperativeHandle(ref, () => ({
    forwardMessage: (messageId) => {
      setDraft((previous) => ({ ...previous, mode: "forward", forwardMessageId: messageId }));
      setTimeout(() => toRef.current?.focus(), 0);
    },
    hasUnsent: () => hasUnsentText(threadId),
  }));

  const send = async () => {
    if (busy.current) return;
    const to = toRef.current?.flush() ?? { values: current.to, ok: true };
    const cc = ccRef.current?.flush() ?? { values: current.cc, ok: true };
    const text = current.text;
    const next: { to?: string; text?: string } = {};
    if (to.ok && to.values.length === 0) next.to = "Add at least one recipient in To.";
    if (mode === "reply" && !text.trim()) next.text = "Write a message before sending.";
    setErrors(next);
    if (!to.ok || !cc.ok || next.to || next.text) return;

    busy.current = true;
    setOutcome(null);
    try {
      const result =
        mode === "reply"
          ? await reply.mutateAsync({ to: to.values, cc: cc.values, text, in_reply_to_message_id: messages.at(-1)?.id ?? "" })
          : await forward.mutateAsync({ to: to.values, cc: cc.values, text, message_id: forwardId });
      if (result.status === "sent") {
        // Only the box that was sent is emptied; the other mode keeps its draft.
        const fresh = freshDraft(detail);
        setDraft((previous) => ({ ...previous, mode: "reply", forwardMessageId: null, [mode]: fresh[mode] }));
        setOutcome({ kind: "sent" });
      } else {
        setOutcome({ kind: "unknown" });
      }
    } catch (error) {
      setOutcome({ kind: "error", text: sendFailureText(error) });
    } finally {
      busy.current = false;
    }
  };

  const isForward = mode === "forward";
  return (
    <section aria-label={isForward ? "Forward" : "Reply"} className="rounded-xl border border-border-strong bg-surface-2/60 p-3">
      <div className="flex flex-wrap items-center justify-between gap-2">
        <h3 className="m-0 font-serif text-sm font-semibold text-text">{isForward ? "Forward" : "Reply"}</h3>
        <button
          type="button"
          role="switch"
          aria-checked={isForward}
          disabled={sending}
          onClick={() => {
            setErrors({});
            setDraft((previous) => ({ ...previous, mode: previous.mode === "forward" ? "reply" : "forward" }));
          }}
          className="inline-flex items-center gap-2 rounded-lg px-1.5 py-1 text-xs text-muted hover:bg-surface-3 hover:text-text disabled:opacity-50"
        >
          <span
            aria-hidden
            className={cn("relative h-4 w-7 rounded-full border border-border-strong transition-colors", isForward ? "bg-accent" : "bg-surface-3")}
          >
            <span className={cn("absolute top-0.5 size-2.5 rounded-full bg-text transition-[left]", isForward ? "left-3.5 bg-accent-fg" : "left-0.5")} />
          </span>
          Forward
        </button>
      </div>

      {restored && !outcome ? <p className="mt-1.5 text-xs text-muted">Restored your unsent draft.</p> : null}

      <div className="mt-2 space-y-1.5">
        <RecipientField
          ref={toRef}
          label="To"
          values={current.to}
          onChange={(to) => edit({ to })}
          error={errors.to}
          disabled={sending}
        />
        <RecipientField ref={ccRef} label="Cc" values={current.cc} onChange={(cc) => edit({ cc })} disabled={sending} />
        {!isForward && detail.reply_defaults.subject ? (
          <p className="pl-9 text-xs break-words text-muted">Subject: {detail.reply_defaults.subject}</p>
        ) : null}
      </div>

      {isForward ? (
        <div id={forwardNoteId} className="mt-2 rounded-lg border border-info/25 bg-info/10 px-3 py-2 text-xs text-text/90">
          <p>
            The text of the message you choose is added below your note for you. Attachments are not carried over. To and Cc start empty.
          </p>
          <label className="mt-1.5 flex flex-wrap items-center gap-2">
            <span className="text-muted">Message to forward</span>
            <select
              value={forwardId}
              disabled={sending}
              onChange={(event) => setDraft((previous) => ({ ...previous, forwardMessageId: event.target.value }))}
              className="h-8 max-w-full min-w-0 flex-1 rounded-lg border border-border-strong bg-surface px-2 text-xs text-text focus-visible:ring-2 focus-visible:ring-accent/40 focus-visible:outline-none"
            >
              {messages.map((message) => (
                <option key={message.id} value={message.id}>
                  {(message.from_owner ? "You" : message.from) || "(unknown sender)"}, {formatMessageDate(message.date)}
                </option>
              ))}
            </select>
          </label>
        </div>
      ) : null}

      <div className="mt-2">
        <label htmlFor={textId} className="mb-1 block text-xs font-medium text-muted">
          {isForward ? "Your note (optional)" : "Message"}
        </label>
        <Textarea
          ref={textRef}
          id={textId}
          rows={5}
          value={current.text}
          disabled={sending}
          aria-invalid={errors.text ? true : undefined}
          aria-describedby={[errors.text ? textErrorId : null, isForward ? forwardNoteId : null].filter(Boolean).join(" ") || undefined}
          onChange={(event) => edit({ text: event.target.value })}
          className="resize-y"
        />
        {errors.text ? (
          <p id={textErrorId} role="alert" className="mt-1 text-xs text-danger">
            {errors.text}
          </p>
        ) : null}
      </div>

      {outcome?.kind === "unknown" ? (
        <div role="alert" className="mt-2 flex items-start gap-2 rounded-lg border border-warn/30 bg-warn/10 px-3 py-2 text-sm">
          <TriangleAlert aria-hidden className="mt-0.5 size-4 shrink-0 text-warn" />
          <div className="min-w-0 flex-1">
            <p className="text-text">
              Gmail did not confirm this message, so it may have been sent. Your draft is kept below. Check the thread (and your Sent mail)
              before you send again, or it may go out twice.
            </p>
            <Button size="sm" variant="secondary" className="mt-2" onClick={onReload}>
              Reload thread to check
            </Button>
          </div>
        </div>
      ) : null}
      {outcome?.kind === "error" ? (
        <div role="alert" className="mt-2 flex items-start gap-2 rounded-lg border border-danger/30 bg-danger/10 px-3 py-2 text-sm">
          <CircleAlert aria-hidden className="mt-0.5 size-4 shrink-0 text-danger" />
          <p className="min-w-0 flex-1 text-text">{outcome.text}</p>
        </div>
      ) : null}
      {outcome?.kind === "sent" ? (
        <p role="status" className="mt-2 flex items-center gap-2 text-sm text-ok">
          <CircleCheck aria-hidden className="size-4" />
          Sent. The new message is the last one above.
        </p>
      ) : null}

      <div className="mt-3 flex items-center justify-end gap-2">
        <Button variant="primary" loading={sending} onClick={() => void send()}>
          {sending ? null : <Send aria-hidden className="size-4" />}
          {sending ? "Sending" : "Send"}
        </Button>
      </div>
    </section>
  );
}
