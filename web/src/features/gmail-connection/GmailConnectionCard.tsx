import { useState } from "react";
import { api, ApiError } from "@/api/client";
import type { GmailConnection } from "@/api/models";
import { useApiMutation } from "@/api/mutations";
import { Banner } from "@/components/ui/banner";
import { Button } from "@/components/ui/button";
import { ConfirmDialog, Dialog } from "@/components/ui/dialog";
import { Card } from "@/features/settings/parts";
import { browser } from "./browser";
import { forgetMail, useConnectGmail, useGmailConnection } from "./hooks";
import { PERMISSIONS_URL } from "./words";

const reload = () => browser.replace("/settings");

/** The person's own Gmail: connect it, see which one is connected, take it away again. */
export function GmailConnectionCard() {
  const connection = useGmailConnection();
  const connect = useConnectGmail();
  const [confirming, setConfirming] = useState(false);
  // Disconnected here, but Google couldn't be told: say so before the page is loaded again.
  const [unrevoked, setUnrevoked] = useState(false);
  const disconnect = useApiMutation<void, { revoked: boolean }>({
    send: () => api.delete("/api/gmail/connection", { idempotent: false }),
    onSuccess: async ({ revoked }) => {
      await forgetMail();
      if (revoked) reload();
      else setUnrevoked(true);
    },
    errorTitle: "Couldn't disconnect Gmail",
  });

  const [deleting, setDeleting] = useState(false);
  const answer = useApiMutation<boolean, GmailConnection>({
    send: (delete_saved) =>
      api.post<GmailConnection>("/api/gmail/connection/different-mailbox", { delete_saved }, { idempotent: false }).catch((error: unknown) => {
        // Answered already, say in another tab: show what is true now, under the reason.
        if (error instanceof ApiError && error.code === "already_answered") void connection.refetch();
        throw error;
      }),
    onSuccess: async () => {
      await forgetMail();
      reload();
    },
    errorTitle: "Couldn't save your answer",
  });

  const data: GmailConnection | undefined = connection.data;
  // The owner's mailbox comes from the deployment: it can be disconnected here, and connected only with the script.
  const owner = data?.owner === true;
  if (!data || (!data.available && data.state === "not_connected" && !owner)) return null;
  const disconnectButton = (
    <Button variant="danger" loading={disconnect.isPending} onClick={() => setConfirming(true)}>
      Disconnect
    </Button>
  );

  return (
    <Card id="gmail-heading" title="Gmail">
      <div className="space-y-3 text-sm text-text">
        {answer.error instanceof ApiError && answer.error.code === "already_answered" ? <Banner tone="warn">{answer.error.message}</Banner> : null}
        {owner && data.different_mailbox ? (
          <>
            <p className="break-words">
              The key is now for <strong className="font-medium break-all">{data.address}</strong>, which looks like a different mailbox from before. Nothing was
              deleted, and no mail is read until you answer.
            </p>
            <div className="flex flex-wrap gap-2">
              <Button variant="primary" loading={answer.isPending} onClick={() => answer.mutate(false)}>
                Same mailbox, new address: keep
              </Button>
              <Button variant="danger" disabled={answer.isPending} onClick={() => setDeleting(true)}>
                Different mailbox: delete
              </Button>
            </div>
          </>
        ) : owner ? (
          data.state === "not_connected" ? (
            <p>
              Gmail is disconnected, and what was stored from it is deleted. To connect again, run{" "}
              <code>scripts/gmail_connect.py</code> and deploy (setup guide).
            </p>
          ) : (
            <>
              <p className="break-words">
                {data.state === "connected" ? "Connected: " : "Google no longer accepts the connection to "}
                <strong className="font-medium break-all">{data.address}</strong>.
              </p>
              {data.state === "needs_reconnect" ? (
                <p>Run the connect script again and deploy (setup guide). Reconnecting the same mailbox deletes nothing.</p>
              ) : null}
              <p className="text-muted">
                Disconnecting deletes what Winnowbox stored from this mailbox. Your labels, actions, rules and settings stay.
              </p>
              {disconnectButton}
            </>
          )
        ) : data.state === "not_connected" ? (
          <>
            <p>Connect your own Gmail to use it here in place of the sample mailbox. Winnowbox then:</p>
            <ul className="list-disc space-y-1 pl-5">
              <li>reads, labels, archives and sends mail when you click</li>
              <li>can never delete mail for good</li>
              <li>lets no AI read it unless you choose one under Your AI and this Winnowbox allows that</li>
            </ul>
            <p className="text-muted">
              While Google hasn&rsquo;t verified Winnowbox, only people on its test list can connect, and Google shows a warning first.
            </p>
            <Button variant="primary" loading={connect.isPending} onClick={() => connect.mutate()}>
              Connect Gmail
            </Button>
          </>
        ) : data.state === "connected" ? (
          <>
            <p className="break-words">
              Connected: <strong className="font-medium break-all">{data.address}</strong>
              {data.connected_at ? `, since ${new Date(data.connected_at).toLocaleDateString("en-US", { dateStyle: "long" })}` : ""}.
            </p>
            {data.available ? null : <p>It is paused for now, so you see the sample mailbox.</p>}
            {disconnectButton}
          </>
        ) : (
          <>
            <p>
              Google no longer accepts the connection{data.address ? <> to <span className="break-all">{data.address}</span></> : null}. It
              expired or was removed.
            </p>
            <div className="flex flex-wrap gap-2">
              {data.available ? (
                <Button variant="primary" loading={connect.isPending} onClick={() => connect.mutate()}>
                  Reconnect
                </Button>
              ) : null}
              {disconnectButton}
            </div>
          </>
        )}
      </div>
      <ConfirmDialog
        open={confirming}
        onOpenChange={setConfirming}
        title="Disconnect Gmail?"
        description={
          owner
            ? "This ends Winnowbox's permission at Google and deletes the history of actions and runs, Fresh Start runs, saved subjects and labels, and your agreement to the hosted AI. Nothing in Gmail changes. It can't be undone."
            : "This ends Winnowbox's permission at Google, deletes the saved key here, and puts the sample mailbox back."
        }
        confirmLabel="Disconnect"
        onConfirm={() => disconnect.mutate()}
      />
      <ConfirmDialog
        open={deleting}
        onOpenChange={setDeleting}
        title="Delete what was saved?"
        description="This deletes the history of actions and runs, Fresh Start runs, saved subjects and labels, and your agreement to the hosted AI. Nothing in Gmail changes. It can't be undone."
        confirmLabel="Delete"
        onConfirm={() => answer.mutate(true)}
      />
      <Dialog open={unrevoked} onOpenChange={(open) => (open ? undefined : reload())} title="Disconnected here" className="max-w-sm">
        <p className="text-sm text-text">
          Google couldn&rsquo;t be reached.{" "}
          {owner ? "What was stored is deleted, and the key won\u2019t be used again." : "We deleted our saved key."} Also remove Winnowbox from{" "}
          <a href={PERMISSIONS_URL} target="_blank" rel="noopener noreferrer" className="font-medium text-accent underline underline-offset-2">
            your Google account&rsquo;s permissions
          </a>
          .
        </p>
        <div className="mt-4 flex justify-end">
          <Button variant="primary" onClick={reload}>
            Continue
          </Button>
        </div>
      </Dialog>
    </Card>
  );
}
