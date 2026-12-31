import { useQueryClient } from "@tanstack/react-query";
import { Check, Sparkles } from "lucide-react";
import { useId, useState, type FormEvent, type ReactNode } from "react";
import { Link } from "react-router-dom";
import { api, ApiError } from "@/api/client";
import { useSession } from "@/api/hooks";
import { queryKeys } from "@/api/keys";
import type { FreshStartOverview, FreshStartRun, FreshStartRunRequest } from "@/api/models";
import { useApiMutation } from "@/api/mutations";
import { Banner } from "@/components/ui/banner";
import { Button } from "@/components/ui/button";
import { Input } from "@/components/ui/input";
import { Card } from "@/features/settings/parts";
import { cn } from "@/lib/cn";
import { plural } from "./words";

const SIZES = [100, 500, 1000, 3000];

type Scope = FreshStartRunRequest["scope"];
type Depth = FreshStartRunRequest["depth"];

function Choices({ legend, children, note }: { legend: string; children: ReactNode; note?: ReactNode }) {
  return (
    <fieldset>
      <legend className="mb-2 text-sm font-medium text-text">{legend}</legend>
      <div className="flex flex-wrap items-center gap-2">{children}</div>
      {note ? <p className="mt-1.5 text-xs text-muted">{note}</p> : null}
    </fieldset>
  );
}

function Choice({ name, checked, onSelect, children }: { name: string; checked: boolean; onSelect: () => void; children: ReactNode }) {
  return (
    <label
      className={cn(
        "flex min-h-9 cursor-pointer items-center gap-2 rounded-lg border px-3 py-1.5 text-sm transition-colors",
        checked ? "border-accent bg-accent/[0.07] text-text" : "border-border-strong text-muted hover:text-text",
      )}
    >
      <input type="radio" name={name} checked={checked} onChange={onSelect} className="accent-[var(--color-accent)]" />
      {children}
    </label>
  );
}

/** Which company gets what is sent. */
function WhatIsSent({ provider, depth, local }: { provider: FreshStartOverview["provider"]; depth: Depth; local?: boolean }) {
  if (local)
    return (
      <p>
        The sender and subject of each email{depth === "bodies" ? ", the start of the text of the unclear ones," : ""} and the names of your labels are read by the model on
        your own computer. No AI company gets them, unless the program on your computer passes them on. The labels it suggests come back through Winnowbox. Keep this page open while it reads.
      </p>
    );
  if (provider.name === "Built-in demo") return <p>This demo sorts with simple built-in rules on Winnowbox itself. Nothing is sent to an outside company.</p>;
  return (
    <p>
      The sender and subject of each email, and the names of your labels, are sent to <strong className="font-medium text-text">{provider.name}</strong>
      {provider.passes_on ? ", which passes them to the company that runs the AI model" : ""} ({provider.model}).
      {depth === "bodies" ? " The start of the newest message of the unclear emails is sent there too." : ""} Attachments are never sent.
    </p>
  );
}

/** Choose what to read and which labels may be suggested, then start. */
export function SetUp({ overview, onStarted, onBack }: { overview: FreshStartOverview; onStarted: (run: FreshStartRun) => void; onBack?: () => void }) {
  const client = useQueryClient();
  const [size, setSize] = useState<number | "other">(100);
  const [other, setOther] = useState("200");
  const [scope, setScope] = useState<Scope>("inbox");
  const [depth, setDepth] = useState<Depth>("headers");
  const [on, setOn] = useState<ReadonlySet<string>>(() => new Set(overview.presets.filter((p) => p.default_on).map((p) => p.key)));
  const [byHeader, setByHeader] = useState(true);
  const otherId = useId();
  const limit = size === "other" ? Number(other) : size;
  const max = overview.max_per_run;
  const validLimit = Number.isInteger(limit) && limit >= 1 && limit <= max;
  const { demo, unlabelled_count: count } = overview;
  const connected = overview.mailbox !== "not_connected";
  const usedUp = overview.limited && demo.remaining === 0;
  const ownGmail = useSession().data?.user.is_owner === false && overview.mailbox !== "sample";

  const start = useApiMutation<FreshStartRunRequest, FreshStartRun>({
    send: async (body, ctx) => {
      try {
        return await api.post<FreshStartRun>("/api/fresh-start/runs", body, { idempotencyKey: ctx.key });
      } catch (error) {
        // Another tab started one, or who answers changed: show it as it is now.
        if (error instanceof ApiError && (error.code === "run_active" || error.code === "action_not_allowed_here")) void client.invalidateQueries({ queryKey: queryKeys.freshStart });
        throw error;
      }
    },
    onSuccess: onStarted,
    errorTitle: "Couldn't start",
  });

  const submit = (event: FormEvent) => {
    event.preventDefault();
    const presets = overview.presets.filter((p) => on.has(p.key) && !p.existing_label).map((p) => p.key);
    void start.mutateAsync({ limit, scope, depth, presets, newsletters_by_header: byHeader, ai: overview.provider.id }).catch(() => undefined);
  };

  const toggle = (key: string) =>
    setOn((all) => {
      const next = new Set(all);
      if (next.has(key)) next.delete(key);
      else next.add(key);
      return next;
    });

  return (
    <Card
      id="setup-heading"
      title="Set up a run"
      intro={count === null ? undefined : `${count >= max ? `${max.toLocaleString("en-US")} or more emails` : plural(count)} in your inbox ${count === 1 ? "has" : "have"} no label.`}
    >
      <form onSubmit={submit} className="space-y-5">
        {overview.expired_run ? (
          <Banner tone="info">
            Your last Fresh Start run was deleted: a run is kept for 30 days. Labels you approved stay in your mailbox. Start a new run for the rest.
          </Banner>
        ) : null}
        <Choices legend="How many emails" note={`Newest first, never more than ${max.toLocaleString("en-US")} in one run.`}>
          {SIZES.filter((n) => n <= max).map((n) => (
            <Choice key={n} name="size" checked={size === n} onSelect={() => setSize(n)}>
              {n.toLocaleString("en-US")}
            </Choice>
          ))}
          <Choice name="size" checked={size === "other"} onSelect={() => setSize("other")}>
            Other
          </Choice>
          {size === "other" ? (
            <span className="flex items-center gap-2">
              <label htmlFor={otherId} className="sr-only">
                Number of emails
              </label>
              <Input id={otherId} inputMode="numeric" value={other} onChange={(e) => setOther(e.target.value)} aria-invalid={!validLimit} className="w-24" />
              {validLimit ? null : (
                <span role="alert" className="text-xs text-danger">
                  From 1 to {max}.
                </span>
              )}
            </span>
          ) : null}
        </Choices>

        <Choices legend="Where to look">
          <Choice name="scope" checked={scope === "inbox"} onSelect={() => setScope("inbox")}>
            Inbox
          </Choice>
          <Choice name="scope" checked={scope === "all_mail"} onSelect={() => setScope("all_mail")}>
            All mail
          </Choice>
        </Choices>

        <Choices legend="How deep" note="The first pass is always sender and subject only.">
          <Choice name="depth" checked={depth === "headers"} onSelect={() => setDepth("headers")}>
            Sender and subject only
          </Choice>
          <Choice name="depth" checked={depth === "bodies"} onSelect={() => setDepth("bodies")}>
            Also read the text of unclear emails (never attachments)
          </Choice>
        </Choices>

        <fieldset>
          <legend className="mb-1 text-sm font-medium text-text">Labels that may be suggested</legend>
          <p className="mb-2 text-xs text-muted">
            {overview.existing_labels.length > 0 ? "Your own labels are always used first. " : ""}
            Tap a new one to switch it on or off. A new label is only created when you approve it.
          </p>
          <ul className="flex flex-wrap gap-2">
            {overview.presets.map((preset) => (
              <li key={preset.key}>
                {preset.existing_label ? (
                  <span title={preset.description} className="inline-flex min-h-8 items-center gap-1.5 rounded-full border border-ok/40 bg-ok/10 px-3 text-sm text-text">
                    {preset.existing_label}
                    <span className="text-xs text-ok">Your label</span>
                  </span>
                ) : (
                  <button
                    type="button"
                    title={preset.description}
                    aria-pressed={on.has(preset.key)}
                    onClick={() => toggle(preset.key)}
                    className={cn(
                      "inline-flex min-h-8 items-center gap-1.5 rounded-full border px-3 text-sm transition-colors",
                      on.has(preset.key) ? "border-accent bg-accent/10 text-text" : "border-border-strong text-muted hover:text-text",
                    )}
                  >
                    {on.has(preset.key) ? <Check aria-hidden className="size-3.5 text-accent" /> : null}
                    {preset.name}
                  </button>
                )}
              </li>
            ))}
          </ul>
        </fieldset>

        <div>
          <label className="flex cursor-pointer items-start gap-2 text-sm text-text">
            <input type="checkbox" checked={byHeader} onChange={(e) => setByHeader(e.target.checked)} className="mt-0.5 accent-[var(--color-accent)]" />
            Find newsletters by their unsubscribe link, without the AI
          </label>
          <p className="mt-1.5 text-xs text-muted">
            Needs the newsletters label on. {overview.limited ? "These don’t count against the demo. " : ""}Shops&rsquo; mailing lists have the link too, so look before you approve.
          </p>
        </div>

        <div className="space-y-1.5 rounded-xl border border-border bg-surface-2 p-3 text-sm text-muted">
          <WhatIsSent provider={overview.provider} depth={depth} local={overview.local_ai} />
          <p>A run and its suggestions are deleted 30 days after you start it.</p>
          {overview.local_ai ? (
            <p className="text-text">It runs on your computer, so there is no limit on emails and nothing is billed.</p>
          ) : overview.own_ai ? (
            <p className="text-text">This runs on your own AI account, which bills you.</p>
          ) : null}
          {overview.limited ? (
            <>
              <p className="text-text tabular-nums">
                Demo: {plural(demo.limit)} in total, {demo.remaining} left
              </p>
              {demo.remaining > 0 && validLimit && limit > demo.remaining ? <p>The run stops when the demo&rsquo;s emails are used up.</p> : null}
            </>
          ) : null}
          {overview.hosted_ai ? (
            <p>
              This uses Winnowbox&rsquo;s hosted AI, within its daily limit (<Link to="/settings#privacy" className="text-accent underline">Privacy</Link>).
            </p>
          ) : null}
        </div>

        {usedUp ? <Banner tone="warn">This is a demo version, and you&rsquo;ve used its {demo.limit} emails.</Banner> : null}
        {!overview.ai_available ? (
          <Banner tone="warn">
            {overview.own_ai ? "Your AI can't be used right now. Check it in Settings." : ownGmail ? "No AI may read your connected Gmail for this. See Your AI in Settings." : "Unavailable right now. Please check back later."}
          </Banner>
        ) : null}
        {!connected ? <Banner tone="warn">No mailbox is connected.</Banner> : null}

        <div className="flex flex-wrap gap-2">
          <Button type="submit" variant="primary" loading={start.isPending} disabled={!validLimit || usedUp || !overview.ai_available || !connected}>
            {start.isPending ? null : <Sparkles aria-hidden className="size-4" />}
            Start
          </Button>
          {onBack ? (
            <Button variant="ghost" onClick={onBack}>
              Back to the last run
            </Button>
          ) : null}
        </div>
        {onBack ? <p className="text-xs text-muted">Starting a new run leaves behind the suggestions of the last one that you haven&rsquo;t approved, and its Undo buttons.</p> : null}
      </form>
    </Card>
  );
}
