import { ExternalLink } from "lucide-react";
import { useEffect, useRef } from "react";
import { useRun } from "@/api/hooks";
import type { Run } from "@/api/models";
import { Progress } from "@/components/ui/progress";
import { isInFlight, runStatusText } from "@/features/inbox/runs";

const TERMINAL = new Set(["completed", "failed", "unknown", "cancelled"]);

export interface RunProgressProps {
  runId: string;
  /** What the run is doing, for the progress bar's name. */
  label: string;
  /** Called once when the run finishes (done, failed, no answer or cancelled). */
  onSettled?: (run: Run) => void;
}

/** Follows one run: a bar while it works, then what happened. */
export function RunProgress({ runId, label, onSettled }: RunProgressProps) {
  const run = useRun(runId);
  const data = run.data;
  const settled = useRef<string | null>(null);

  useEffect(() => {
    if (data && TERMINAL.has(data.status) && settled.current !== data.id) {
      settled.current = data.id;
      onSettled?.(data);
    }
  }, [data, onSettled]);

  if (run.isError) return <p role="alert" className="text-sm text-danger">Couldn&rsquo;t check on this run.</p>;
  if (!data) return <Progress label={label} />;

  const working = isInFlight(data.status);
  const failed = data.status === "failed" || data.status === "unknown";
  return (
    <div className="space-y-1.5 text-sm">
      {working ? <Progress label={label} /> : null}
      <p role="status" className={failed ? "text-danger" : "text-muted"}>
        {label}: {runStatusText(data.status)}
        {failed && data.error ? `. ${data.error.message}` : ""}
        {data.status === "needs_input" && data.question ? `. ${data.question}` : ""}
      </p>
      {data.session_url && /^https?:\/\//i.test(data.session_url) ? (
        <a
          href={data.session_url}
          target="_blank"
          rel="noopener noreferrer"
          className="inline-flex items-center gap-1.5 text-accent hover:underline"
        >
          Open the Claude session
          <ExternalLink aria-hidden className="size-3.5" />
        </a>
      ) : null}
    </div>
  );
}
