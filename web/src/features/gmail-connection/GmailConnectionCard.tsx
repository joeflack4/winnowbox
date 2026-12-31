import { useState } from "react";
import { api } from "@/api/client";
import type { GmailConnection } from "@/api/models";
import { useApiMutation } from "@/api/mutations";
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

  const data: GmailConnection | undefined = connection.data;
  if (!data || (!data.available && data.state === "not_connected")) return null;
  const disconnectButton = (
    <Button variant="danger" loading={disconnect.isPending} onClick={() => setConfirming(true)}>
      Disconnect
    </Button>
  );

  return (
    <Card id="gmail-heading" title="Gmail">
      <div className="space-y-3 text-sm text-text">
        {data.state === "not_connected" ? (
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
        description="This ends Winnowbox's permission at Google, deletes the saved key here, and puts the sample mailbox back."
        confirmLabel="Disconnect"
        onConfirm={() => disconnect.mutate()}
      />
      <Dialog open={unrevoked} onOpenChange={(open) => (open ? undefined : reload())} title="Disconnected here" className="max-w-sm">
        <p className="text-sm text-text">
          Google couldn&rsquo;t be reached. We deleted our saved key. Also remove Winnowbox from{" "}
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
