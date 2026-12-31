import { Link } from "react-router-dom";
import { useSession, useStatus } from "@/api/hooks";
import { Banner } from "@/components/ui/banner";
import { useGmailConnection } from "@/features/gmail-connection/hooks";

/** Mode and connection notices under the top bar (guide 5.8, 9.9). */
export function StatusBanners() {
  const session = useSession();
  const status = useStatus();
  const gmail = status.data?.gmail.state;
  const runner = status.data?.runner.state;
  const user = session.data?.user;
  const sample = user?.mailbox === "sample";
  // Somebody else's own Gmail (not the owner's): they reconnect it in Settings, and AI is off for it.
  const ownGmail = user !== undefined && !user.is_owner && !sample;
  // Either answer can be the newer one.
  const lost = ownGmail && (user.mailbox === "not_connected" || gmail === "disconnected");
  // The owner's key is for another address than before: nothing is read until they answer on the Gmail card.
  const connection = useGmailConnection(user?.is_owner === true && gmail === "not_connected");
  const asked = connection.data?.different_mailbox === true;
  const demo = !sample && (gmail === "demo" || runner === "demo" || session.data?.mode.gmail === "demo");

  return (
    <div className="space-y-2 empty:hidden">
      {sample ? (
        <Banner tone="info">
          <strong className="font-medium">Sample mailbox:</strong> made-up emails. Nothing here touches a real mailbox.
        </Banner>
      ) : null}
      {demo ? (
        <Banner tone="info">
          <strong className="font-medium">Demo mode.</strong> You&rsquo;re looking at made-up mail. Nothing here touches a real mailbox.
        </Banner>
      ) : null}
      {lost ? (
        <Banner tone="danger" action={<Link to="/settings" className="font-medium text-accent hover:underline">Settings</Link>}>
          Google no longer accepts the connection to your Gmail. Reconnect it in Settings.
        </Banner>
      ) : null}
      {asked && gmail === "not_connected" ? (
        <Banner tone="warn" action={<Link to="/settings" className="font-medium text-accent hover:underline">Answer in Settings</Link>}>
          Gmail&rsquo;s key is for a different address than before. No mail is read until you answer the question in Settings.
        </Banner>
      ) : null}
      {gmail === "not_connected" && !lost && !asked ? (
        <Banner tone="warn" action={<Link to="/settings" className="font-medium text-accent hover:underline">Connections</Link>}>
          Gmail isn&rsquo;t connected yet, so there is no mail to show.
        </Banner>
      ) : null}
      {gmail === "disconnected" && !lost ? (
        <Banner tone="danger" action={<Link to="/settings" className="font-medium text-accent hover:underline">Reconnect steps</Link>}>
          Gmail is disconnected. Reconnect it to see your mail.
        </Banner>
      ) : null}
      {ownGmail && !lost && runner === "disabled" ? <Banner tone="info">AI features are off for connected Gmail.</Banner> : null}
      {!ownGmail && user?.features.includes("inbox") !== false && (runner === "not_connected" || runner === "disabled") ? (
        <Banner tone="warn" action={<Link to="/settings" className="font-medium text-accent hover:underline">Connections</Link>}>
          Claude isn&rsquo;t connected. Actions that need Claude are turned off; the rest still work.
        </Banner>
      ) : null}
    </div>
  );
}
