import { useQuery, useQueryClient } from "@tanstack/react-query";
import { Link } from "react-router-dom";
import { api } from "@/api/client";
import { useSession } from "@/api/hooks";
import { queryKeys } from "@/api/keys";
import type { OwnerAccount, OwnerAccounts, OwnerAccountState } from "@/api/models";
import { useApiMutation } from "@/api/mutations";
import { Badge } from "@/components/ui/badge";
import { FEATURE_CHOICES } from "@/features/account/words";
import { Gate, PageHeader } from "@/features/settings/parts";
import { Switch } from "@/features/settings/Switch";

const day = (iso: string) => new Date(iso).toLocaleDateString([], { year: "numeric", month: "short", day: "numeric" });

/** The owner's page. Anyone else sees what an address that doesn't exist would show; the server answers them 404. */
export function OwnerPage() {
  const isOwner = useSession().data?.user.is_owner ?? false;
  return isOwner ? <Accounts /> : <NotFound />;
}

function NotFound() {
  return (
    <div className="py-16 text-center">
      <h1 className="font-serif text-2xl font-semibold">Page not found</h1>
      <p className="mt-2 text-sm">
        <Link to="/" className="font-medium text-accent hover:underline">
          Go to the start
        </Link>
      </p>
    </div>
  );
}

function Accounts() {
  const accounts = useQuery({ queryKey: queryKeys.ownerAccounts, queryFn: () => api.get<OwnerAccounts>("/api/owner/accounts") });
  return (
    <div className="pb-10">
      <PageHeader title="Accounts" intro="Who has an account and what they use. Switching one off signs it out and blocks sign-in. Nothing is deleted." />
      <Gate query={accounts} what="the accounts" rows={4}>
        {(data) => (
          <>
            <p className="mb-3 text-sm text-muted">
              {data.total === 1 ? "1 account" : `${data.total} accounts`}
              {data.total > data.items.length ? `. Showing the newest ${data.items.length}.` : ""}
            </p>
            <ul className="space-y-2">
              {data.items.map((account) => (
                <Row key={account.id} account={account} />
              ))}
            </ul>
          </>
        )}
      </Gate>
    </div>
  );
}

function Row({ account }: { account: OwnerAccount }) {
  const client = useQueryClient();
  const change = useApiMutation<boolean, OwnerAccountState>({
    send: (enabled, ctx) => api.patch(`/api/owner/accounts/${account.id}`, { enabled }, { idempotencyKey: ctx.key }),
    onSuccess: () => void client.invalidateQueries({ queryKey: queryKeys.ownerAccounts }),
    errorTitle: "Couldn't switch the account",
  });
  const id = `account-${account.id}`;
  const features = FEATURE_CHOICES.filter((c) => account.features.includes(c.key)).map((c) => c.name);
  return (
    <li aria-labelledby={id} className="rounded-xl border border-border bg-surface p-4">
      <div className="flex flex-wrap items-center gap-2">
        <h2 id={id} className="min-w-0 flex-1 text-sm font-medium break-all text-text">
          {account.email}
        </h2>
        {account.is_owner ? <Badge>You</Badge> : null}
        {account.enabled ? null : <Badge>Switched off</Badge>}
        <span id={`${id}-switch`} className="sr-only">
          {`${account.email} is on`}
        </span>
        <Switch checked={account.enabled} disabled={account.is_owner || change.isPending} labelledBy={`${id}-switch`} onCheckedChange={(next) => void change.mutateAsync(next).catch(() => undefined)} />
      </div>
      <dl className="mt-2 grid grid-cols-[max-content_1fr] gap-x-4 gap-y-0.5 text-xs sm:grid-cols-[max-content_1fr_max-content_1fr]">
        <dt className="text-muted">Created</dt>
        <dd>{day(account.created_at)}</dd>
        <dt className="text-muted">Last sign-in</dt>
        <dd>{account.last_sign_in_at ? day(account.last_sign_in_at) : "Never"}</dd>
        <dt className="text-muted">Features</dt>
        <dd>{features.join(", ")}</dd>
        <dt className="text-muted">Fresh Start</dt>
        <dd className="tabular-nums">{`${account.fresh_start_used} of ${account.fresh_start_limit} emails`}</dd>
      </dl>
    </li>
  );
}
