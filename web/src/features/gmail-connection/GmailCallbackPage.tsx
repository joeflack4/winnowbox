import { useEffect, useRef, useState } from "react";
import { Link, Navigate, useLocation } from "react-router-dom";
import { api, ApiError } from "@/api/client";
import { useSession } from "@/api/hooks";
import type { GmailConnection } from "@/api/models";
import { Button, buttonVariants } from "@/components/ui/button";
import { Spinner } from "@/components/ui/spinner";
import { browser } from "./browser";
import { forgetMail, useConnectGmail } from "./hooks";
import { connectError } from "./words";

/**
 * Where Google sends the person back. The session cookie is not sent with that visit itself, so this page
 * hands Google's answer to the server. The code and state are kept in memory only, and leave the address bar at once.
 */
export function GmailCallbackPage() {
  const { search } = useLocation();
  const [answer] = useState(() => {
    const query = new URLSearchParams(search);
    return { state: query.get("state"), code: query.get("code"), error: query.get("error") };
  });
  const session = useSession();
  const signedIn = session.isSuccess && !session.isPlaceholderData;
  const signedOut = session.error instanceof ApiError && session.error.status === 401;
  const sent = useRef(false); // once, also when effects run twice
  const [failure, setFailure] = useState<string | null>(null);
  const connect = useConnectGmail();

  useEffect(() => {
    window.history.replaceState(window.history.state, "", "/gmail/callback");
  }, []);

  useEffect(() => {
    const { state, code, error } = answer;
    if (!signedIn || !state || sent.current) return;
    sent.current = true;
    api.post<GmailConnection>("/api/gmail/connection/finish", { state, code, error }, { idempotent: false }).then(
      async () => {
        await forgetMail();
        browser.replace("/"); // a full load, so that nothing fetched before is shown
      },
      (caught: unknown) => setFailure(connectError(caught)),
    );
  }, [answer, signedIn]);

  if (signedOut) return <Navigate to="/login" replace />;
  const message = failure ?? (answer.state ? null : "There is nothing to finish here, so Gmail isn't connected.");
  const unreachable = !message && session.isError;

  return (
    <main className="mx-auto mt-24 max-w-sm space-y-4 p-4 text-center">
      <h1 className="font-serif text-xl font-semibold text-text">Connect Gmail</h1>
      {message || unreachable ? (
        <>
          <p role="alert" className="text-sm text-text">
            {message ?? "Can't reach Winnowbox, so Gmail isn't connected."}
          </p>
          <div className="flex flex-wrap justify-center gap-2">
            <Button variant="primary" loading={connect.isPending} onClick={() => connect.mutate()}>
              Try again
            </Button>
            <Link to="/settings" className={buttonVariants()}>
              Back to Settings
            </Link>
          </div>
        </>
      ) : (
        <p role="status" className="flex items-center justify-center gap-2 text-sm text-muted">
          <Spinner /> Connecting your Gmail
        </p>
      )}
    </main>
  );
}
