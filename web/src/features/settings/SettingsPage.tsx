import { Minus, Plus } from "lucide-react";
import { useId, useState } from "react";
import { useSession, usePipelineSteps, useSettings, useStatus, useLabels } from "@/api/hooks";
import type { Status } from "@/api/models";
import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import { IconButton } from "@/components/ui/icon-button";
import { AccountCard } from "@/features/account/AccountCard";
import { HelpCard } from "@/features/help/HelpCard";
import { PrivacySection } from "@/features/privacy/PrivacySection";
import { GmailConnectionCard } from "@/features/gmail-connection";
import { formatSyncedAt } from "@/features/inbox/format";
import { MAX_ROW_BUTTONS, MIN_ROW_BUTTONS } from "@/features/inbox/rowlayout";
import { ActionOrder } from "./ActionOrder";
import { SyncCard } from "./CacheCards";
import { useUpdateSettings } from "./hooks";
import { LabelManager } from "./LabelManager";
import { Card, Gate, PageHeader } from "./parts";
import { mergeOrder } from "./reorder";
import { SortableList } from "./SortableList";
import { LabelNamePicker } from "./LabelNamePicker";
import { StringListEditor } from "./StringListEditor";

const MIN_FIRES_PER_HOUR = 1;
const MAX_FIRES_PER_HOUR = 10000;
const MIN_CONCURRENT_RUNS = 1;
const MAX_CONCURRENT_RUNS = 100;

/** Settings: how sections are ordered, which labels are not groups, action order, labels and connections. */
export function SettingsPage() {
  const session = useSession();
  const inbox = session.data?.user.features.includes("inbox") ?? true;
  // The Claude connection, its limit and the skills it runs are the owner's alone.
  const owner = session.data?.user.is_owner ?? true;
  return (
    <div className="space-y-5 pb-10">
      <PageHeader
        title="Settings"
        intro={
          !inbox
            ? "Your account and your labels. Changes show here only after the server has saved them."
            : owner
              ? "How your inbox is arranged, and what Winnowbox is connected to. Changes show here only after the server has saved them."
              : "Your account, and how your inbox is arranged. Changes show here only after the server has saved them."
        }
      />
      <AccountCard />
      <HelpCard />
      <GmailConnectionCard />
      <PrivacySection inbox={inbox} />
      {inbox ? <SyncCard /> : null}
      {inbox ? (
        <Card
          id="section-order-heading"
          title="Section order"
          intro="Base labels only. A label's unconfirmed ?label section always follows it, so it has no place of its own."
        >
          <SectionOrder />
        </Card>
      ) : null}
      <Card
        id="non-groups-heading"
        title="Labels that are not groups"
        intro="These are tags on an email, not places it lives. They never make a section. Matching ignores upper and lower case."
      >
        <NonGroups />
      </Card>
      {inbox ? (
        <Card
          id="row-buttons-heading"
          title="Buttons on each row"
          intro="The first N of Move to group, Label, Archive, then your actions. Anything cut is in the row's ellipsis menu, which is always there."
        >
          <RowButtons />
        </Card>
      ) : null}
      {inbox && owner ? (
        <Card
          id="fire-cap-heading"
          title="Claude runs per hour"
          intro="How many AI skill runs Winnowbox may start per hour; runs over the limit stay queued until there is room."
        >
          <NumberSetting field="runner_max_fires_per_hour" label="Runs per hour" min={MIN_FIRES_PER_HOUR} max={MAX_FIRES_PER_HOUR} />
        </Card>
      ) : null}
      {inbox && owner ? (
        <Card
          id="concurrency-cap-heading"
          title="Claude runs at once"
          intro="How many AI skill runs may be active together; the rest stay queued. A run waiting for your answer does not count."
        >
          <NumberSetting field="runner_max_concurrent_runs" label="Runs at once" min={MIN_CONCURRENT_RUNS} max={MAX_CONCURRENT_RUNS} />
        </Card>
      ) : null}
      {inbox ? (
        <Card id="action-order-heading" title="Action order">
          <ActionOrder />
        </Card>
      ) : null}
      <Card id="labels-heading" title="Labels">
        <LabelManager />
      </Card>
      {inbox && owner ? (
        <>
          <Card id="connections-heading" title="Connections">
            <Connections />
          </Card>
          <Card id="pipeline-heading" title="Pipeline steps" intro="The steps Apply to jobs can run. Read only for now.">
            <PipelineSteps />
          </Card>
        </>
      ) : null}
    </div>
  );
}

function SectionOrder() {
  const settings = useSettings();
  const labels = useLabels();
  const update = useUpdateSettings();

  return (
    <Gate query={settings} what="the settings">
      {(saved) => (
        <Gate query={labels} what="the labels">
          {(all) => {
            const bases = all.filter((label) => !label.is_ai && label.groupable).map((label) => label.name);
            const names = mergeOrder(saved.label_order, bases);
            return (
              <SortableList
                items={names.map((name) => ({ id: name, name }))}
                label="Section order"
                itemName={(item) => item.name}
                startAt={2}
                save={async (ids) => void (await update.mutateAsync({ label_order: ids }))}
                fixedFirst={
                  <li className="flex items-center gap-2 rounded-xl border border-dashed border-border bg-surface py-2 pr-3 pl-3">
                    <span className="w-8 shrink-0" aria-hidden />
                    <span aria-hidden className="w-5 shrink-0 text-right text-xs text-muted tabular-nums">
                      1
                    </span>
                    <span className="flex-1 text-sm">Uncategorized</span>
                    <Badge>Always first</Badge>
                  </li>
                }
                renderItem={(item) => <span className="font-mono text-sm">{item.name}</span>}
              />
            );
          }}
        </Gate>
      )}
    </Gate>
  );
}

/** A stepper for how many buttons a row shows, 1 to 10. Each step is saved at once and the inbox follows. */
function RowButtons() {
  const settings = useSettings();
  const update = useUpdateSettings();
  const valueId = useId();
  return (
    <Gate query={settings} what="the settings" rows={1}>
      {(saved) => {
        const set = (next: number) => void update.mutateAsync({ row_buttons: next }).catch(() => undefined);
        return (
          <div role="group" aria-label="Buttons on each row" className="flex items-center gap-2">
            <IconButton
              icon={Minus}
              label="Fewer buttons"
              disabled={update.isPending || saved.row_buttons <= MIN_ROW_BUTTONS}
              className="size-9 border border-border"
              onClick={() => set(saved.row_buttons - 1)}
            />
            <output id={valueId} aria-live="polite" className="w-8 text-center text-lg font-medium tabular-nums text-text">
              {saved.row_buttons}
            </output>
            <IconButton
              icon={Plus}
              label="More buttons"
              disabled={update.isPending || saved.row_buttons >= MAX_ROW_BUTTONS}
              className="size-9 border border-border"
              onClick={() => set(saved.row_buttons + 1)}
            />
            <span className="text-sm text-muted">of {MAX_ROW_BUTTONS} at most. On a narrow phone, fewer may fit.</span>
          </div>
        );
      }}
    </Gate>
  );
}

/** A limit on AI skill runs. Saved with the button, so a half-typed number never counts. */
function NumberSetting({ field, label, min, max }: { field: "runner_max_fires_per_hour" | "runner_max_concurrent_runs"; label: string; min: number; max: number }) {
  const settings = useSettings();
  const update = useUpdateSettings();
  const inputId = useId();
  const [draft, setDraft] = useState<string | null>(null);
  return (
    <Gate query={settings} what="the settings" rows={1}>
      {(saved) => {
        const text = draft ?? String(saved[field]);
        const n = Number(text);
        const valid = /^\d+$/.test(text) && n >= min && n <= max;
        const save = () => void update.mutateAsync({ [field]: n }).then(() => setDraft(null)).catch(() => undefined);
        return (
          <div className="flex flex-wrap items-center gap-2">
            <label htmlFor={inputId} className="text-sm text-text">{label}</label>
            <input
              id={inputId}
              inputMode="numeric"
              value={text}
              aria-invalid={!valid}
              onChange={(e) => setDraft(e.target.value)}
              className="h-9 w-24 rounded-md border border-border bg-surface px-2 text-center tabular-nums text-text"
            />
            <Button disabled={update.isPending || !valid || text === String(saved[field])} onClick={save}>
              Save
            </Button>
            <span className="text-sm text-muted">{valid ? `A whole number from ${min} to ${max}.` : `Enter a whole number from ${min} to ${max}.`}</span>
          </div>
        );
      }}
    </Gate>
  );
}

function NonGroups() {
  const settings = useSettings();
  const update = useUpdateSettings();
  return (
    <Gate query={settings} what="the settings" rows={2}>
      {(saved) => (
        <div className="space-y-5">
          <StringListEditor
            label="Prefixes"
            noun="prefix"
            placeholder="priority:"
            emptyText="No prefixes. Every label can be a group."
            values={saved.non_group_prefixes}
            save={async (next) => void (await update.mutateAsync({ non_group_prefixes: next }))}
          />
          <LabelNamePicker
            values={saved.non_group_names}
            save={async (next) => void (await update.mutateAsync({ non_group_names: next }))}
          />
        </div>
      )}
    </Gate>
  );
}

const GMAIL_TEXT: Record<Status["gmail"]["state"], string> = {
  connected: "Connected",
  demo: "Demo (made-up mail)",
  not_connected: "Not connected",
  disconnected: "Disconnected. Reconnect it to see your mail.",
};
const RUNNER_TEXT: Record<Status["runner"]["state"], string> = {
  connected: "Connected",
  demo: "Demo (pretend Claude)",
  disabled: "Turned off",
  not_connected: "Not connected",
};

function Connections() {
  const status = useStatus();
  const session = useSession();
  return (
    <Gate query={status} what="the connection status" rows={3}>
      {(data) => (
        <dl className="grid grid-cols-[max-content_1fr] gap-x-6 gap-y-2 text-sm">
          <dt className="text-muted">Gmail</dt>
          <dd>{GMAIL_TEXT[data.gmail.state]}</dd>
          <dt className="text-muted">Claude</dt>
          <dd>
            {RUNNER_TEXT[data.runner.state]}
            {data.runner.state === "connected" ? (
              <span className="text-muted"> ({data.runner.delivery === "callback" ? "answers sent back to the app" : "answers read through Gmail"})</span>
            ) : null}
          </dd>
          <dt className="text-muted">Last sync</dt>
          <dd>{formatSyncedAt(data.sync.synced_at)}{data.sync.synced_at && !data.sync.complete ? " (not finished)" : ""}</dd>
          <dt className="text-muted">Mode</dt>
          <dd>
            {session.data
              ? `Gmail: ${session.data.mode.gmail === "demo" ? "demo" : "real"}. Claude: ${session.data.mode.runner}.`
              : "Not known yet."}
          </dd>
        </dl>
      )}
    </Gate>
  );
}

function PipelineSteps() {
  const steps = usePipelineSteps();
  return (
    <div className="space-y-3">
      <Gate query={steps} what="the pipeline steps" rows={3}>
        {(list) =>
          list.length === 0 ? (
            <p className="text-sm text-muted">No pipeline steps yet.</p>
          ) : (
            <ol aria-label="Pipeline steps" className="space-y-1.5">
              {[...list]
                .sort((a, b) => a.position - b.position)
                .map((step) => (
                  <li key={step.key} className="flex flex-wrap items-baseline gap-x-3 rounded-xl border border-border bg-surface-2 px-3 py-2 text-sm">
                    <span className="w-5 text-right text-xs text-muted tabular-nums">{step.position}</span>
                    <span className="min-w-0 flex-1">{step.label}</span>
                    <code className="font-mono text-xs text-muted">{step.skill}</code>
                  </li>
                ))}
            </ol>
          )
        }
      </Gate>
      <div className="flex items-center gap-2">
        <Button disabled aria-describedby="sync-skill-later">
          Sync from skill
        </Button>
        <Badge id="sync-skill-later" tone="info">
          Later
        </Badge>
      </div>
    </div>
  );
}
