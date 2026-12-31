import { useEffect } from "react";
import { useLocation } from "react-router-dom";
import { useSession } from "@/api/hooks";
import { AiAccountsCard } from "@/features/account/AiAccountsCard";
import { YourData } from "@/features/account/YourData";
import { SavedMailCard } from "@/features/settings/CacheCards";
import { Card } from "@/features/settings/parts";
import { HostedAiCard } from "./HostedAiCard";

/** Settings, Privacy: who reads the email, what is kept and where, and one's own data. */
export function PrivacySection({ inbox }: { inbox: boolean }) {
  const user = useSession().data?.user;
  const { hash } = useLocation();
  useEffect(() => {
    if (hash === "#privacy") document.getElementById("privacy")?.scrollIntoView?.();
  }, [hash]);
  return (
    <section aria-labelledby="privacy-heading" id="privacy" className="space-y-5">
      <h2 id="privacy-heading" className="font-serif text-xl font-semibold text-text">
        Privacy
      </h2>
      <HostedAiCard />
      <AiAccountsCard />
      {inbox ? <SavedMailCard /> : null}
      {user ? (
        <Card id="your-data-heading" title="Your data">
          <YourData user={user} />
        </Card>
      ) : null}
    </section>
  );
}
