import { Link } from "react-router-dom";
import { Button } from "@/components/ui/button";
import { Spinner } from "@/components/ui/spinner";
import { cancelJob, dismiss, useActivities } from "./jobs";

/** What the model on this computer is doing for a skill, with Cancel, and why it stopped when it couldn't. */
export function LocalAiActivity() {
  const activities = useActivities();
  if (activities.length === 0) return null;
  return (
    <div aria-label="Your computer's model" role="region" className="fixed top-24 left-3 z-40 w-80 max-w-[calc(100vw-1.5rem)] space-y-2 sm:top-auto sm:bottom-4">
      {activities.map((activity) => (
        <div key={activity.id} className="rounded-xl border border-border bg-surface-2 p-3 text-sm shadow-lg">
          {activity.problem ? (
            <>
              <p role="alert" className="text-danger">
                {activity.problem}
              </p>
              <div className="mt-2 flex items-center justify-between gap-2">
                <Link to="/settings#your-ai-heading" className="text-accent hover:underline" onClick={() => dismiss(activity.id)}>
                  Open the setup
                </Link>
                <Button size="sm" variant="ghost" onClick={() => dismiss(activity.id)}>
                  Dismiss
                </Button>
              </div>
            </>
          ) : (
            <div className="flex items-center gap-2">
              <Spinner className="size-4" />
              <p role="status" className="min-w-0 flex-1 text-text">
                Your computer is reading {activity.emails} {activity.emails === 1 ? "email" : "emails"}. Keep this page open.
              </p>
              <Button size="sm" variant="ghost" onClick={() => cancelJob(activity.id)}>
                Cancel
              </Button>
            </div>
          )}
        </div>
      ))}
    </div>
  );
}
