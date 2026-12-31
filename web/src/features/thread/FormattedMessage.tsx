import { useQueryClient } from "@tanstack/react-query";
import { ImageOff } from "lucide-react";
import { useRef, useState, useEffect } from "react";
import { api } from "@/api/client";
import { queryKeys } from "@/api/keys";
import type { FormattedBody } from "@/api/models";
import { errorMessage } from "@/api/mutations";
import { forgetSavedThreads } from "@/cache/device-cache";
import { Button } from "@/components/ui/button";
import { holdBack, loadPictures } from "./pictures";

/** A message can ask to be any height. Past this it scrolls inside its frame, and what is below stays in reach. */
export const MAX_FRAME_HEIGHT = 2400;

/**
 * The page the message is shown in. The server has already made the HTML safe; this adds a second wall: nothing
 * loads but pictures from this app itself (and the app's own policy, which the frame inherits, says the same).
 */
export function framedDocument(html: string): string {
  return `<!doctype html><html><head><meta charset="utf-8">
<meta http-equiv="Content-Security-Policy" content="default-src 'none'; img-src 'self' data:; style-src 'unsafe-inline'; base-uri 'none'; form-action 'none'">
<meta name="referrer" content="no-referrer"><meta http-equiv="x-dns-prefetch-control" content="off">
<style>html,body{margin:0;background:#fff;color:#111}body{padding:12px;font:14px/1.5 system-ui,sans-serif;overflow-wrap:anywhere;display:flow-root}img{max-width:100%;height:auto}table{max-width:100%}</style>
</head><body>${holdBack(html)}</body></html>`;
}

/**
 * A message as it was written (ticket 113). Pictures from elsewhere are not asked for until "Show images".
 *
 * The frame has no `allow-scripts`, so nothing in the message can run. `allow-same-origin` lets the pictures be
 * asked for with the session (they come from this app) and lets the page measure the frame's height.
 */
export function FormattedMessage({ messageId, initial, title }: { messageId: string; initial: FormattedBody; title: string }) {
  const client = useQueryClient();
  // What "Show images" or a change of the sender's setting answered. A newer copy of the thread replaces it.
  const [answer, setAnswer] = useState<{ from: FormattedBody; body: FormattedBody } | null>(null);
  const body = answer && answer.from === initial ? answer.body : initial;
  const [busy, setBusy] = useState(false);
  const [problem, setProblem] = useState<string | null>(null);
  const frame = useRef<HTMLIFrameElement>(null);
  const [height, setHeight] = useState(120);

  const measure = () => {
    const root = frame.current?.contentDocument?.body;
    if (root) setHeight(Math.min(MAX_FRAME_HEIGHT, Math.ceil(root.getBoundingClientRect().height)));
  };
  const stopLoading = useRef<() => void>(() => undefined);
  const loaded = () => {
    measure();
    stopLoading.current();
    const doc = frame.current?.contentDocument;
    if (doc) stopLoading.current = loadPictures(doc, measure);
  };
  useEffect(() => () => stopLoading.current(), []);
  useEffect(() => {
    const element = frame.current;
    if (!element || typeof ResizeObserver === "undefined") return;
    const observer = new ResizeObserver(() => measure()); // a narrower window makes the message taller
    observer.observe(element);
    return () => observer.disconnect();
  }, []);

  const run = async (work: () => Promise<void>) => {
    setBusy(true);
    setProblem(null);
    try {
      await work();
    } catch (error) {
      setProblem(errorMessage(error));
    } finally {
      setBusy(false);
    }
  };

  const read = async (images: boolean) => {
    const next = await api.get<FormattedBody>(`/api/messages/${encodeURIComponent(messageId)}/formatted${images ? "?images=true" : ""}`);
    setAnswer({ from: initial, body: next });
  };

  const setAlways = (allowed: boolean) =>
    run(async () => {
      await api.post("/api/image-senders", { sender: body.sender, allowed });
      // Copies of this sender's other emails may hold picture addresses: they are dropped from memory and from
      // this device. (The server refuses those addresses anyway.)
      if (!allowed) await forgetSavedThreads(client);
      await read(false);
      // other open messages, from the same sender, are read again
      void client.invalidateQueries({ queryKey: [queryKeys.thread("")[0]] });
    });

  const blocked = !body.images_shown && body.blocked_images > 0;
  return (
    <div className="space-y-2">
      {blocked ? (
        <div className="flex flex-wrap items-center gap-x-2 gap-y-1 rounded-lg border border-border px-2.5 py-1.5 text-xs text-muted">
          <ImageOff aria-hidden className="size-3.5 shrink-0" />
          <span>
            {body.sender_allowed && !body.can_allow_sender
              ? "Images are hidden: this message couldn’t be confirmed as really from this sender."
              : "Images from elsewhere are hidden, so the sender can’t tell you opened this."}
          </span>
          <Button size="sm" variant="secondary" disabled={busy} onClick={() => void run(() => read(true))}>
            Show images
          </Button>
          {body.can_allow_sender && !body.sender_allowed ? (
            <Button size="sm" variant="ghost" disabled={busy} onClick={() => void setAlways(true)}>
              Always show from {body.sender}
            </Button>
          ) : null}
        </div>
      ) : null}
      {!blocked && body.images_shown && body.can_allow_sender && !body.sender_allowed ? (
        <Button size="sm" variant="ghost" disabled={busy} onClick={() => void setAlways(true)}>
          Always show images from {body.sender}
        </Button>
      ) : null}
      {body.sender_allowed ? (
        <p className="flex flex-wrap items-center gap-x-2 text-xs text-muted">
          <span>Images from {body.sender} are always shown.</span>
          <Button size="sm" variant="ghost" disabled={busy} onClick={() => void setAlways(false)}>
            Stop always showing
          </Button>
        </p>
      ) : null}
      {problem ? (
        <p role="alert" className="text-xs text-danger">
          {problem}
        </p>
      ) : null}
      <iframe
        ref={frame}
        title={title}
        sandbox="allow-same-origin allow-popups allow-popups-to-escape-sandbox"
        referrerPolicy="no-referrer"
        srcDoc={framedDocument(body.html)}
        onLoad={loaded}
        style={{ height }}
        className="block w-full rounded-lg border-0 bg-white [color-scheme:light]"
      />
    </div>
  );
}
