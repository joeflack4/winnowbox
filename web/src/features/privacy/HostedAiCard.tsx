import { useQuery, useQueryClient } from "@tanstack/react-query";
import { useId, useState } from "react";
import { api } from "@/api/client";
import { queryKeys } from "@/api/keys";
import type { AiHosted, AiHostedRequest } from "@/api/models";
import { useApiMutation } from "@/api/mutations";
import { Banner } from "@/components/ui/banner";
import { Button } from "@/components/ui/button";
import { ConfirmDialog } from "@/components/ui/dialog";
import { Card, Gate } from "@/features/settings/parts";
import { Switch } from "@/features/settings/Switch";
import { SKILL_LIBRARY_KEY } from "@/features/skills/aiNotice";
import { about, dollars, readerWords } from "./words";

/** Which AI reads this person's email, and the switch for Winnowbox's hosted AI with its daily limit. */
export function HostedAiCard() {
  // What is used today changes with every run: asked again each time the page is opened.
  const hosted = useQuery({ queryKey: queryKeys.hostedAi, queryFn: () => api.get<AiHosted>("/api/ai/hosted"), refetchOnMount: "always" });
  return (
    <Card id="ai-reader-heading" title="AI and your email" intro="Which AI reads your email, and who receives the text.">
      <Gate query={hosted} what="the AI setting" rows={3}>
        {(view) => <Hosted view={view} />}
      </Gate>
    </Card>
  );
}

function Hosted({ view }: { view: AiHosted }) {
  const client = useQueryClient();
  const labelId = useId();
  const aboutId = useId();
  const [asking, setAsking] = useState(false);
  const change = useApiMutation<AiHostedRequest, AiHosted>({
    send: (body) => api.put("/api/ai/hosted", body),
    onSuccess: (data) => {
      client.setQueryData(queryKeys.hostedAi, data);
      // Who answers changed: everything that says so is loaded again.
      for (const queryKey of [queryKeys.aiSettings, queryKeys.freshStart, SKILL_LIBRARY_KEY]) void client.invalidateQueries({ queryKey });
    },
    errorTitle: "Couldn't change the hosted AI",
  });
  const now = readerWords(view);
  const on = view.on && !view.needs_agreement;
  const offered = view.available;
  const limit = `${dollars(view.daily_limit_micro_usd)} a day, about ${about(view.actions_per_day)} actions (estimate)`;
  const turnOff = () => void change.mutateAsync({ on: false }).catch(() => undefined);

  return (
    <div className="space-y-4 text-sm">
      <div role="status" aria-label="Who reads your email now" className="rounded-xl border border-border bg-surface-2 p-3">
        <p className="font-medium text-text">Now: {now.who}</p>
        <p className="text-muted">{now.receives}</p>
      </div>

      <div className="flex items-start justify-between gap-4">
        <div className="min-w-0">
          <p id={labelId} className="font-medium text-text">
            Use Winnowbox&rsquo;s hosted AI
          </p>
          <p id={aboutId} className="max-w-prose text-muted">
            {view.statement}
          </p>
        </div>
        <Switch
          checked={on}
          disabled={change.isPending || (!view.on && !view.available)}
          labelledBy={labelId}
          describedBy={aboutId}
          onCheckedChange={(next) => (next ? setAsking(true) : turnOff())}
        />
      </div>

      {!view.available ? <Banner tone="warn">{view.unavailable_reason}</Banner> : null}
      {view.needs_agreement ? (
        <Banner
          tone="warn"
          action={
            <span className="flex gap-2">
              <Button size="sm" disabled={!view.available} onClick={() => setAsking(true)}>
                Read and agree
              </Button>
              <Button size="sm" variant="ghost" onClick={turnOff}>
                Switch off
              </Button>
            </span>
          }
        >
          What you agreed to has changed, or your mail has (a Gmail connected or taken away). Nothing is sent to the hosted AI until you agree again.
        </Banner>
      ) : null}

      {offered ? (
        <>
          <dl className="space-y-1 text-muted">
            {view.unlimited ? (
              <>
                <Row term="Daily limit">None for you, as the owner. Your use is counted.</Row>
                <Row term="Used today">{dollars(view.used_micro_usd)}</Row>
              </>
            ) : (
              <>
                <Row term="Daily limit">{limit}</Row>
                <Row term="Used today">
                  {dollars(view.used_micro_usd)}, about {about(view.actions_left)} actions left
                </Row>
              </>
            )}
            <Row term="Resets">
              {new Date(view.resets_at).toLocaleString(undefined, { weekday: "short", hour: "numeric", minute: "2-digit" })} (midnight UTC)
            </Row>
          </dl>
          <p className="text-xs text-muted">
            An action is one request to the AI. The estimate is for one on {view.typical_action_emails} emails of about{" "}
            {view.typical_action_email_chars.toLocaleString("en-US")} characters each, about {dollars(view.typical_action_micro_usd)}. Longer emails
            cost more. There is also one limit for everyone together.
          </p>
          {view.everyone_used_up ? <Banner tone="warn">Today&rsquo;s limit for everyone is used up, or nearly. Use your own AI, or try again tomorrow.</Banner> : null}
          {!view.unlimited && view.on && !view.everyone_used_up && view.actions_left === 0 ? (
            <Banner tone="warn">Your limit for today is used up. Use your own AI, or try again tomorrow.</Banner>
          ) : null}
        </>
      ) : null}
      <p className="text-muted">
        <a href="#your-ai-heading" className="font-medium text-accent underline underline-offset-2 hover:text-accent-strong">
          Use your own AI account instead
        </a>
        : it has none of these limits.
      </p>

      <ConfirmDialog
        open={asking}
        onOpenChange={setAsking}
        title="Send your email to the hosted AI?"
        description={`${view.statement} ${view.unlimited ? "" : `The limit is ${limit}. `}This replaces any other AI you chose. You can switch it off at any time.`}
        confirmLabel="Agree and switch on"
        tone="primary"
        onConfirm={() =>
          // Refused because the text changed, say: load the current one.
          void change.mutateAsync({ on: true, version: view.version }).catch(() => client.invalidateQueries({ queryKey: queryKeys.hostedAi }))
        }
      />
    </div>
  );
}

function Row({ term, children }: { term: string; children: React.ReactNode }) {
  return (
    <div className="flex flex-wrap gap-x-2">
      <dt className="text-text">{term}:</dt>
      <dd className="tabular-nums">{children}</dd>
    </div>
  );
}
