import { useQueryClient } from "@tanstack/react-query";
import { useState } from "react";
import { queryKeys } from "@/api/keys";
import type { FreshStartOverview, FreshStartRun } from "@/api/models";
import { Gate, PageHeader } from "@/features/settings/parts";
import { useOverview, useRunDriver } from "./hooks";
import { Review } from "./Review";
import { RunPanel } from "./RunPanel";
import { SetUp } from "./SetUp";

/** Fresh Start: suggest labels for a pile of unlabelled email, and approve them. */
export function FreshStartPage() {
  const overview = useOverview();
  const driver = useRunDriver();
  const client = useQueryClient();
  // The person asked for a new run although there is an earlier one.
  const [again, setAgain] = useState(false);

  const started = (run: FreshStartRun) => {
    client.setQueryData<FreshStartOverview>(queryKeys.freshStart, (old) => old && { ...old, latest_run: run });
    setAgain(false);
    void driver.drive(run.id);
  };

  return (
    <div className="space-y-5 pb-10">
      <PageHeader title="Fresh Start" intro="A big pile of email with no labels? Get a label suggested for each one. Nothing changes until you approve it." />
      <Gate query={overview} what="Fresh Start" rows={5}>
        {(data) => {
          const run = data.latest_run;
          if (!run || again) return <SetUp overview={data} onStarted={started} onBack={run ? () => setAgain(false) : undefined} />;
          return (
            <>
              <RunPanel run={run} overview={data} driver={driver} onAgain={() => setAgain(true)} />
              <Review key={run.id} run={run} overview={data} />
            </>
          );
        }}
      </Gate>
    </div>
  );
}
