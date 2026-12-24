import { useMutation, useQuery } from "@tanstack/react-query";
import { Check } from "lucide-react";
import { useSearchParams } from "react-router-dom";
import { api } from "@/api/client";
import { queryKeys } from "@/api/keys";
import type { BillingInfo, Plan } from "@/api/models";
import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import { Gate, PageHeader } from "@/features/settings/parts";
import { cn } from "@/lib/cn";

const day = (iso: string) => new Date(iso).toLocaleDateString([], { year: "numeric", month: "long", day: "numeric" });

/** Send the browser to the payment page that the server names. */
function usePaymentPage(path: "checkout" | "portal") {
  return useMutation({
    mutationFn: (body?: { plan: Plan["id"] }) => api.post<{ url: string }>(`/api/billing/${path}`, body),
    onSuccess: ({ url }) => window.location.assign(url),
  });
}

/** The plans. Payment is a switch on the server: while it's off, the buttons can't be pressed. */
export function PlansPage() {
  const [params] = useSearchParams();
  const billing = useQuery({ queryKey: queryKeys.billing, queryFn: () => api.get<BillingInfo>("/api/billing") });
  return (
    <div className="pb-10">
      <PageHeader title="Plans" intro="What Winnowbox will cost. You can use the free plan now." />
      <Gate query={billing} what="the plans" rows={4}>
        {(info) => <Plans info={info} backFromPaying={params.get("from") === "checkout"} />}
      </Gate>
    </div>
  );
}

function Plans({ info, backFromPaying }: { info: BillingInfo; backFromPaying: boolean }) {
  const checkout = usePaymentPage("checkout");
  const portal = usePaymentPage("portal");
  const open = info.payments !== "off";
  const { current } = info;
  const error = checkout.error ?? portal.error;
  return (
    <div className="space-y-4">
      {open ? null : (
        <p role="status" className="rounded-xl border border-info/30 bg-info/10 p-3 text-sm text-text">
          <strong className="font-semibold">Payments aren&rsquo;t open yet.</strong> You can look at the plans, but you can&rsquo;t choose a paid one, and nothing is charged.
        </p>
      )}
      {backFromPaying && current.state === "free" ? (
        <p role="status" className="rounded-xl border border-border bg-surface p-3 text-sm text-text">
          Waiting for the payment to be confirmed. This can take a minute.
        </p>
      ) : null}
      {current.state === "problem" ? (
        <p role="alert" className="rounded-xl border border-danger/30 bg-danger/10 p-3 text-sm text-danger">
          The last payment didn&rsquo;t work. Please check your payment details.
        </p>
      ) : null}
      {error ? (
        <p role="alert" className="rounded-xl border border-danger/30 bg-danger/10 p-3 text-sm text-danger">
          {error instanceof Error ? error.message : "Something went wrong. Try again."}
        </p>
      ) : null}
      <ul aria-label="Plans" className="grid gap-4 md:grid-cols-3">
        {info.plans.map((plan) => {
          const mine = plan.id === current.plan;
          return (
            <li key={plan.id} className={cn("flex flex-col rounded-2xl border bg-surface p-5", mine ? "border-accent" : "border-border")}>
              <div className="flex items-center justify-between gap-2">
                <h2 className="font-serif text-lg font-semibold text-text">{plan.name}</h2>
                {mine ? <Badge tone="accent">Your plan</Badge> : null}
              </div>
              <p className="mt-2 text-text">
                <span className="text-2xl font-semibold tabular-nums">${plan.usd_per_month}</span>
                <span className="text-sm text-muted"> a month</span>
              </p>
              <p className="mt-1 text-sm text-muted">{plan.for_whom}</p>
              <ul className="mt-4 flex-1 space-y-2 text-sm text-text">
                {plan.includes.map((line) => (
                  <li key={line} className="flex gap-2">
                    <Check aria-hidden className="mt-0.5 size-4 shrink-0 text-ok" />
                    <span>{line}</span>
                  </li>
                ))}
              </ul>
              {mine && current.ends_at ? <p className="mt-4 text-sm text-muted">Ends on {day(current.ends_at)}.</p> : null}
              {mine && current.renews_at ? <p className="mt-4 text-sm text-muted">Renews on {day(current.renews_at)}.</p> : null}
              {plan.usd_per_month === 0 ? null : mine ? (
                <Button className="mt-5 w-full" loading={portal.isPending} onClick={() => portal.mutate(undefined)}>
                  Change or end
                </Button>
              ) : (
                <Button
                  variant="primary"
                  className="mt-5 w-full"
                  disabled={!open}
                  loading={checkout.isPending && checkout.variables?.plan === plan.id}
                  onClick={() => checkout.mutate({ plan: plan.id })}
                >
                  {open ? `Choose ${plan.name}` : "Not open yet"}
                </Button>
              )}
            </li>
          );
        })}
      </ul>
      <p className="text-sm text-muted">
        {info.prices_are_examples ? "These prices are examples and may change. " : ""}
        Payment will go through Stripe. Winnowbox never sees a card number.
      </p>
    </div>
  );
}
