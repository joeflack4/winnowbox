import { useQuery } from "@tanstack/react-query";
import { api } from "@/api/client";
import { queryKeys } from "@/api/keys";
import type { AiProviderList } from "@/api/models";
import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import { Card, Gate } from "@/features/settings/parts";

/** AI accounts that could be connected later. Nothing here can be switched on, and there is no box for a key. */
export function AiAccountsCard() {
  const providers = useQuery({ queryKey: queryKeys.aiProviders, queryFn: () => api.get<AiProviderList>("/api/ai-providers"), staleTime: 5 * 60_000 });
  return (
    <Card id="ai-accounts-heading" title="AI accounts" intro="Using your own AI account isn't possible yet. This is how each one would connect.">
      <Gate query={providers} what="the AI accounts" rows={3}>
        {(data) => (
          <ul aria-label="AI accounts" className="space-y-2">
            {data.items.map((provider) => (
              <li key={provider.key} className="flex flex-wrap items-start gap-x-3 gap-y-2 rounded-xl border border-border bg-surface-2 px-3 py-2.5">
                <div className="min-w-0 flex-1 basis-52 text-sm">
                  <p className="font-medium text-text">{provider.name}</p>
                  <p className="text-muted">{provider.how}</p>
                  <p className="text-xs text-muted">{provider.note}</p>
                </div>
                <div className="flex items-center gap-2">
                  <Badge tone="info">Coming soon</Badge>
                  <Button size="sm" disabled={!provider.enabled} aria-label={`Connect ${provider.name}`}>
                    Connect
                  </Button>
                </div>
              </li>
            ))}
          </ul>
        )}
      </Gate>
    </Card>
  );
}
