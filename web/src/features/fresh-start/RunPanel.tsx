import { useQueryClient } from "@tanstack/react-query";
import { Link } from "react-router-dom";
import { api } from "@/api/client";
import { queryKeys } from "@/api/keys";
import type { FreshStartOverview, FreshStartRun } from "@/api/models";
import { useApiMutation } from "@/api/mutations";
import { Banner } from "@/components/ui/banner";
import { Button } from "@/components/ui/button";
import { Progress } from "@/components/ui/progress";
import { PLANS_PATH } from "@/features/account/words";
import { Card } from "@/features/settings/parts";
import { storeRun, type useRunDriver } from "./hooks";
import { isReading, pauseWords, plural } from "./words";

export interface RunPanelProps {
  run: FreshStartRun;
  overview: FreshStartOverview;
  driver: ReturnType<typeof useRunDriver>;
  onAgain: () => void;
}

function Pass({ label, done, total }: { label: string; done: number; total: number }) {
  return (
    <div>
      <p className="mb-1 text-sm text-text">
        {label}
        {total > 0 ? (
          <span className="text-muted tabular-nums">
            {" "}
            &middot; {done} of {total}
          </span>
        ) : null}
      </p>
      <Progress label={label} done={done} total={total} className="h-1.5" />
    </div>
  );
}

const ENDED = { paused: "Paused", ready: "Done reading", cancelled: "Stopped", failed: "This run couldn't finish" } as const;

/** Where the run stands: reading, paused or finished, with what can be done about it. */
export function RunPanel({ run, overview, driver, onAgain }: RunPanelProps) {
  const client = useQueryClient();
  const cancel = useApiMutation<void, FreshStartRun>({
    send: (_vars, ctx) => api.post(`/api/fresh-start/runs/${run.id}/cancel`, undefined, { idempotencyKey: ctx.key }),
    onSuccess: (data) => {
      storeRun(client, data);
      void client.invalidateQueries({ queryKey: queryKeys.proposals(run.id) });
    },
    errorTitle: "Couldn't stop the run",
  });

  // The one who answers now is named on the button: only pressing it sends the rest there.
  const confirm = useApiMutation<void, FreshStartRun>({
    send: (_vars, ctx) => api.post(`/api/fresh-start/runs/${run.id}/confirm-ai`, { ai: overview.provider.id }, { idempotencyKey: ctx.key }),
    onSuccess: (data) => {
      storeRun(client, data);
      void driver.drive(run.id);
    },
    errorTitle: "Couldn't go on",
  });

  const changed = run.pause_reason === "ai_changed";
  const reading = isReading(run);
  const stopped = run.status === "cancelled";
  const working = driver.driving && !stopped;
  const unfinished = reading || run.status === "paused";
  const canContinue = unfinished && !driver.driving && run.pause_reason !== "demo_limit" && !changed;
  const title = working ? "Reading your emails" : isReading(run) ? "Paused" : ENDED[run.status as keyof typeof ENDED];

  return (
    <Card id="run-heading" title={title}>
      <div className="space-y-3">
        {unfinished || run.total > 0 ? (
          <>
            <Pass label="First pass: sender and subject" done={run.pass1_done} total={run.total} />
            {run.depth === "bodies" ? <Pass label="Second pass: text of unclear emails" done={run.pass2_done} total={run.pass2_total} /> : null}
          </>
        ) : null}
        <p role="status" className="text-sm text-muted tabular-nums">
          {plural(run.proposed, "suggestion")} waiting &middot; {run.unclear} unclear &middot; {run.approved} approved &middot; {run.rejected} rejected
        </p>
        {!working && reading ? <p className="text-sm text-muted">Nothing is read while this page is closed. Press Continue to go on.</p> : null}
        {!working && run.status === "paused" && run.pause_reason ? (
          <Banner
            tone="warn"
            action={
              run.pause_reason === "demo_limit" && PLANS_PATH ? (
                <Link to={PLANS_PATH} className="font-medium text-accent hover:underline">
                  See plans
                </Link>
              ) : undefined
            }
          >
            {changed
              ? `Who answers changed after this run started, so nothing more was sent. ${
                  overview.local_ai
                    ? "The rest would be read by the model on your computer."
                    : overview.ai_available
                    ? `The rest would go to ${overview.provider.name}${overview.own_ai ? ", on your own account" : ""}${overview.provider.passes_on ? ", which passes it to the company that runs the model" : ""}.`
                    : "No AI can be used for it now. See Your AI in Settings."
                }`
              : pauseWords(run.pause_reason, overview.demo.limit, overview.own_ai, overview.hosted_ai)}
          </Banner>
        ) : null}
        {run.status === "ready" && run.total === 0 ? <p className="text-sm text-muted">No unlabelled emails were found.</p> : null}
        {driver.problem && unfinished && !working ? <Banner tone="danger">{driver.problem} Everything so far is saved.</Banner> : null}
        <div className="flex flex-wrap gap-2">
          {changed && unfinished && overview.ai_available && !driver.driving ? (
            <Button variant="primary" loading={confirm.isPending} onClick={() => void confirm.mutateAsync().catch(() => void client.invalidateQueries({ queryKey: queryKeys.freshStart }))}>
              {overview.local_ai ? "Read the rest on this computer" : `Send the rest to ${overview.provider.name}`}
            </Button>
          ) : null}
          {canContinue ? (
            <Button variant="primary" onClick={() => void driver.drive(run.id)}>
              Continue
            </Button>
          ) : null}
          {unfinished ? (
            <Button
              loading={cancel.isPending}
              onClick={() => {
                driver.stop();
                void cancel.mutateAsync().catch(() => undefined);
              }}
            >
              Stop
            </Button>
          ) : (
            <Button onClick={onAgain}>Start another run</Button>
          )}
        </div>
      </div>
    </Card>
  );
}
