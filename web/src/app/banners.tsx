import { Link } from "react-router-dom";
import { useSession, useStatus } from "@/api/hooks";
import { Banner } from "@/components/ui/banner";

/** Mode and connection notices under the top bar (guide 5.8, 9.9). */
export function StatusBanners() {
  const session = useSession();
  const status = useStatus();
  const gmail = status.data?.gmail.state;
  const runner = status.data?.runner.state;
  const demo = gmail === "demo" || runner === "demo" || session.data?.mode.gmail === "demo";

  return (
    <div className="space-y-2 empty:hidden">
      {demo ? (
        <Banner tone="info">
          <strong className="font-medium">Demo mode.</strong> You&rsquo;re looking at made-up mail. Nothing here touches a real mailbox.
        </Banner>
      ) : null}
      {gmail === "not_connected" ? (
        <Banner tone="warn" action={<Link to="/settings" className="font-medium text-accent hover:underline">Connections</Link>}>
          Gmail isn&rsquo;t connected yet, so there is no mail to show.
        </Banner>
      ) : null}
      {gmail === "disconnected" ? (
        <Banner tone="danger" action={<Link to="/settings" className="font-medium text-accent hover:underline">Reconnect steps</Link>}>
          Gmail is disconnected. Reconnect it to see your mail.
        </Banner>
      ) : null}
      {runner === "not_connected" || runner === "disabled" ? (
        <Banner tone="warn" action={<Link to="/settings" className="font-medium text-accent hover:underline">Connections</Link>}>
          Claude isn&rsquo;t connected. Actions that need Claude are turned off; the rest still work.
        </Banner>
      ) : null}
    </div>
  );
}
