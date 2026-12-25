import { useQueryClient } from "@tanstack/react-query";
import { Link } from "react-router-dom";
import { api } from "@/api/client";
import { useSession } from "@/api/hooks";
import { queryKeys } from "@/api/keys";
import type { AccountUser, Feature } from "@/api/models";
import { useApiMutation } from "@/api/mutations";
import { Card } from "@/features/settings/parts";
import { Switch } from "@/features/settings/Switch";
import { PasswordForm } from "./PasswordForm";
import { FEATURE_CHOICES, PLANS_PATH } from "./words";
import { YourData } from "./YourData";

/** Who is signed in, which parts of the app they use, their password and their data. */
export function AccountCard() {
  const session = useSession();
  const client = useQueryClient();
  const update = useApiMutation<Feature[], AccountUser>({
    send: (features, ctx) => api.patch("/api/account", { features }, { idempotencyKey: ctx.key }),
    onSuccess: () => void client.invalidateQueries({ queryKey: queryKeys.session }),
    errorTitle: "Couldn't change the features",
  });
  const user = session.data?.user;
  if (!user) return null;
  return (
    <Card id="account-heading" title="Account">
      <div className="space-y-5">
        <dl className="grid grid-cols-[max-content_1fr] gap-x-6 text-sm">
          <dt className="text-muted">Email</dt>
          <dd className="min-w-0 break-all">{user.email}</dd>
        </dl>
        <fieldset className="space-y-3">
          <legend className="mb-2 text-sm font-medium text-text">Features</legend>
          {FEATURE_CHOICES.map((choice) => {
            const on = user.features.includes(choice.key);
            const last = on && user.features.length === 1;
            const id = `feature-${choice.key}`;
            return (
              <div key={choice.key} className="flex items-start gap-3">
                <Switch
                  checked={on}
                  disabled={update.isPending || last}
                  labelledBy={id}
                  describedBy={`${id}-about`}
                  onCheckedChange={(next) =>
                    void update
                      .mutateAsync(FEATURE_CHOICES.map((c) => c.key).filter((k) => (k === choice.key ? next : user.features.includes(k))))
                      .catch(() => undefined)
                  }
                />
                <div className="min-w-0 text-sm">
                  <p id={id} className="font-medium text-text">
                    {choice.name}
                  </p>
                  <p id={`${id}-about`} className="text-xs text-muted">
                    {choice.about}
                    {last ? " At least one has to stay on." : ""}
                  </p>
                </div>
              </div>
            );
          })}
        </fieldset>
        <div>
          <h3 className="mb-2 text-sm font-medium text-text">Password</h3>
          <p className="mb-2 text-xs text-muted">An account made with Google has no password to change.</p>
          <div className="max-w-sm">
            <PasswordForm />
          </div>
        </div>
        {user.is_owner ? (
          <Link to="/owner" className="mr-4 inline-block text-sm font-medium text-accent hover:underline">
            Accounts
          </Link>
        ) : null}
        {PLANS_PATH ? (
          <Link to={PLANS_PATH} className="inline-block text-sm font-medium text-accent hover:underline">
            Plans
          </Link>
        ) : null}
        <YourData user={user} />
      </div>
    </Card>
  );
}
