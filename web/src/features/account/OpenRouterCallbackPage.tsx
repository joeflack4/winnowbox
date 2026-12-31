import { useEffect, useRef, useState } from "react";
import { Link, Navigate, useLocation } from "react-router-dom";
import { api, ApiError } from "@/api/client";
import { useSession } from "@/api/hooks";
import type { AiSettings } from "@/api/models";
import { buttonVariants } from "@/components/ui/button";
import { Spinner } from "@/components/ui/spinner";
import { browser } from "@/features/gmail-connection/browser";

/**
 * Where OpenRouter sends the person back. As with Google, the session cookie is not sent with that visit itself,
 * so this page hands the one-time code to the server. It leaves the address bar at once.
 */
export function OpenRouterCallbackPage() {
  const { search } = useLocation();
  const [answer] = useState(() => {
    const query = new URLSearchParams(search);
    return { state: query.get("state"), code: query.get("code") };
  });
  const session = useSession();
  const signedIn = session.isSuccess && !session.isPlaceholderData;
  const signedOut = session.error instanceof ApiError && session.error.status === 401;
  const sent = useRef(false); // once, also when effects run twice
  const [failure, setFailure] = useState<string | null>(null);

  useEffect(() => {
    window.history.replaceState(window.history.state, "", "/ai/openrouter/callback");
  }, []);

  useEffect(() => {
    const { state, code } = answer;
    if (!signedIn || !state || !code || sent.current) return;
    sent.current = true;
    api.post<AiSettings>("/api/ai/openrouter/finish", { state, code }, { idempotent: false }).then(
      () => browser.replace("/settings"),
      (caught: unknown) => setFailure(caught instanceof ApiError ? caught.message : "OpenRouter wasn't connected."),
    );
  }, [answer, signedIn]);

  if (signedOut) return <Navigate to="/login" replace />;
  const message = failure ?? (answer.state && answer.code ? null : "OpenRouter wasn't connected.");
  const unreachable = !message && session.isError;

  return (
    <main className="mx-auto mt-24 max-w-sm space-y-4 p-4 text-center">
      <h1 className="font-serif text-xl font-semibold text-text">Connect OpenRouter</h1>
      {message || unreachable ? (
        <>
          <p role="alert" className="text-sm text-text">
            {message ?? "Can't reach Winnowbox, so OpenRouter isn't connected."}
          </p>
          <Link to="/settings" className={buttonVariants()}>
            Back to Settings
          </Link>
        </>
      ) : (
        <p role="status" className="flex items-center justify-center gap-2 text-sm text-muted">
          <Spinner /> Connecting OpenRouter
        </p>
      )}
    </main>
  );
}
