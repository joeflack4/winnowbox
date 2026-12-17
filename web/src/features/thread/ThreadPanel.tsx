import { X } from "lucide-react";
import { useEffect, useMemo, useRef, useState, type KeyboardEvent } from "react";
import { useThreadDetail } from "@/api/hooks";
import type { ThreadMessage } from "@/api/models";
import { errorMessage } from "@/api/mutations";
import { Banner } from "@/components/ui/banner";
import { Button } from "@/components/ui/button";
import { IconButton } from "@/components/ui/icon-button";
import { Skeleton } from "@/components/ui/skeleton";
import { useToast } from "@/components/ui/toast";
import type { ThreadPanelProps } from "@/features/inbox/slots";
import { hasUnsentText, openPanels, panelMounted, panelUnmounted } from "./drafts";
import { MessageCard } from "./MessageCard";
import { ReplyBox, type ReplyBoxHandle } from "./ReplyBox";

/** Threads longer than this show only the newest few messages in full. */
export const LONG_THREAD = 6;
/** How many of the newest messages stay open in a long thread. */
export const OPEN_RECENT = 2;

/** Messages oldest first (stable for equal dates). */
function oldestFirst(messages: readonly ThreadMessage[]): ThreadMessage[] {
  return messages
    .map((message, index) => ({ message, index, time: Date.parse(message.date) }))
    .sort((a, b) => (Number.isNaN(a.time) || Number.isNaN(b.time) ? a.index - b.index : a.time - b.time || a.index - b.index))
    .map((entry) => entry.message);
}

/**
 * The open thread (guide 9.3): one card per message, oldest first, then the reply box. In a long
 * thread the older messages are one line each and open on click. Bodies are read when the panel
 * opens and dropped soon after it closes; an unsent draft is kept in memory (see `drafts.ts`).
 */
export function ThreadPanel({ thread, focus, onClose }: ThreadPanelProps) {
  const detail = useThreadDetail(thread.id);
  const { toast } = useToast();
  const replyRef = useRef<ReplyBoxHandle>(null);
  const [toggled, setToggled] = useState<ReadonlySet<string>>(new Set());
  const subject = thread.subject.trim() || "(no subject)";
  const threadId = thread.id;

  // Closing or collapsing the section unmounts this panel. Say so if a typed message is waiting.
  useEffect(() => {
    panelMounted(threadId);
    return () => {
      panelUnmounted(threadId);
      setTimeout(() => {
        if (openPanels(threadId) === 0 && hasUnsentText(threadId)) {
          toast({
            title: "Draft kept",
            description: "Your unsent message is saved until you leave this page. Open the thread again to continue.",
            tone: "info",
          });
        }
      }, 0);
    };
  }, [threadId, toast]);

  const messages = useMemo(() => oldestFirst(detail.data?.messages ?? []), [detail.data?.messages]);
  const isLong = messages.length > LONG_THREAD;
  const isOpen = (message: ThreadMessage, index: number) => {
    const byDefault = !isLong || index >= messages.length - OPEN_RECENT;
    return toggled.has(message.id) ? !byDefault : byDefault;
  };
  const toggle = (id: string) =>
    setToggled((previous) => {
      const next = new Set(previous);
      if (next.has(id)) next.delete(id);
      else next.add(id);
      return next;
    });
  const olderCount = Math.max(0, messages.length - OPEN_RECENT);
  const allOlderOpen = messages.slice(0, olderCount).every((message, index) => isOpen(message, index));

  const onKeyDown = (event: KeyboardEvent<HTMLElement>) => {
    if (event.key === "Escape" && !event.defaultPrevented) {
      event.stopPropagation();
      onClose();
    }
  };

  return (
    // eslint-disable-next-line jsx-a11y/no-noninteractive-element-interactions -- Escape closes the open thread
    <section
      aria-label={`Thread: ${subject}`}
      aria-busy={detail.isFetching && !detail.data ? true : undefined}
      onKeyDown={onKeyDown}
      className="animate-rise mt-1 space-y-3 rounded-xl border border-border bg-bg/40 p-3"
    >
      <div className="flex items-center justify-between gap-2">
        <p className="min-w-0 truncate text-xs text-muted">
          {detail.data ? `${messages.length} ${messages.length === 1 ? "message" : "messages"}` : "Loading messages"}
        </p>
        <div className="flex items-center gap-1">
          {isLong ? (
            <Button
              size="sm"
              variant="ghost"
              onClick={() =>
                setToggled(
                  allOlderOpen
                    ? new Set()
                    : new Set(messages.slice(0, olderCount).filter((message, index) => !isOpen(message, index)).map((message) => message.id)),
                )
              }
            >
              {allOlderOpen ? "Collapse older messages" : `Open all ${olderCount} older messages`}
            </Button>
          ) : null}
          <IconButton icon={X} label="Close thread" onClick={onClose} />
        </div>
      </div>

      {detail.isPending ? (
        <div className="space-y-2" aria-label="Loading messages">
          <Skeleton className="h-20 w-full" />
          <Skeleton className="h-16 w-full" />
        </div>
      ) : null}

      {detail.isError && !detail.data ? (
        <Banner
          tone="danger"
          action={
            <Button size="sm" variant="secondary" onClick={() => void detail.refetch()}>
              Try again
            </Button>
          }
        >
          Couldn&rsquo;t load this thread. {errorMessage(detail.error)}
        </Banner>
      ) : null}

      {detail.data ? (
        <>
          {isLong ? (
            <p className="text-xs text-muted">
              {olderCount} older {olderCount === 1 ? "message is" : "messages are"} folded into one line each. Tap one to read it.
            </p>
          ) : null}
          <ol className="mx-0 mt-0 mb-2 list-none space-y-3 p-0" aria-label="Messages, oldest first">
            {messages.map((message, index) => (
              <MessageCard
                key={message.id}
                message={message}
                expanded={isOpen(message, index)}
                onToggle={isLong && index < messages.length - OPEN_RECENT || toggled.has(message.id) ? () => toggle(message.id) : undefined}
                position={{ index: index + 1, total: messages.length }}
                onForward={(id) => replyRef.current?.forwardMessage(id)}
              />
            ))}
          </ol>
          <ReplyBox ref={replyRef} detail={detail.data} focus={focus} onReload={() => void detail.refetch()} />
        </>
      ) : null}
    </section>
  );
}
