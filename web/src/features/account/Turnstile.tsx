import { useEffect, useRef, useState } from "react";

/** Cloudflare's script, from the exact address its documentation names. */
const SCRIPT = "https://challenges.cloudflare.com/turnstile/v0/api.js?render=explicit";

interface TurnstileApi {
  render: (element: HTMLElement, options: Record<string, unknown>) => string;
  remove: (widgetId: string) => void;
}

declare global {
  interface Window {
    turnstile?: TurnstileApi;
  }
}

let loading: Promise<void> | null = null;

function loadScript(): Promise<void> {
  if (window.turnstile) return Promise.resolve();
  loading ??= new Promise((resolve, reject) => {
    const script = document.createElement("script");
    script.src = SCRIPT;
    script.async = true;
    script.onload = () => resolve();
    script.onerror = () => {
      loading = null; // the next try loads it again
      script.remove();
      reject(new Error("not loaded"));
    };
    document.head.append(script);
  });
  return loading;
}

/**
 * The bot check on the sign-up page, only when the server names a site key. `onToken` gets the one-time token, or
 * null when it stops being good. To ask for a new token, give this a new `key`.
 */
export function Turnstile({ siteKey, onToken }: { siteKey: string; onToken: (token: string | null) => void }) {
  const box = useRef<HTMLDivElement>(null);
  const report = useRef(onToken);
  const [failed, setFailed] = useState(false);

  useEffect(() => {
    report.current = onToken;
  });

  useEffect(() => {
    let widget: string | null = null;
    let gone = false;
    loadScript().then(
      () => {
        if (gone || !box.current || !window.turnstile) return;
        widget = window.turnstile.render(box.current, {
          sitekey: siteKey,
          action: "signup",
          size: "flexible",
          callback: (token: string) => {
            setFailed(false);
            report.current(token);
          },
          "expired-callback": () => report.current(null),
          "error-callback": () => {
            setFailed(true);
            report.current(null);
          },
        });
      },
      () => {
        if (!gone) setFailed(true);
      },
    );
    return () => {
      gone = true;
      if (widget !== null) window.turnstile?.remove(widget);
    };
  }, [siteKey]);

  return (
    <div>
      <div ref={box} />
      {failed ? (
        <p role="alert" className="text-sm text-danger">
          The bot check didn&rsquo;t load. Turn off blockers for this page, then reload it.
        </p>
      ) : null}
    </div>
  );
}
