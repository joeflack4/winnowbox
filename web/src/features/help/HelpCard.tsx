import { useId } from "react";
import { Link } from "react-router-dom";
import { useSession, useSettings } from "@/api/hooks";
import { useUpdateSettings } from "@/features/settings/hooks";
import { Card } from "@/features/settings/parts";
import { Switch } from "@/features/settings/Switch";
import { useHelpEnabled } from "./api";

/** The switch for the robot, on the Settings page. Nothing where this copy has no help assistant. */
export function HelpCard() {
  const enabled = useHelpEnabled();
  const settings = useSettings();
  const update = useUpdateSettings();
  const owner = useSession().data?.user.is_owner ?? false;
  const id = useId();
  if (!enabled) return null;
  const on = settings.data?.help_assistant;
  return (
    <Card
      id="help-heading"
      title="Help"
      intro="A small robot at the bottom right answers questions about using Winnowbox, from its documentation. It never sees your mail."
    >
      <div className="space-y-4">
        <div className="flex items-center justify-between gap-4">
          <div className="min-w-0">
            <p id={id} className="text-sm text-text">Help assistant</p>
            <p id={`${id}-hint`} className="text-xs text-muted">Saved with your account, for all your devices.</p>
          </div>
          <Switch
            checked={on ?? true}
            disabled={on === undefined || update.isPending}
            onCheckedChange={(next) => void update.mutateAsync({ help_assistant: next }).catch(() => undefined)}
            labelledBy={id}
            describedBy={`${id}-hint`}
          />
        </div>
        <p className="flex flex-wrap gap-x-5 gap-y-1 border-t border-border pt-4 text-sm">
          <Link to="/help" className="text-accent underline underline-offset-2">Open the help pages</Link>
          {owner ? <Link to="/help-desk" className="text-accent underline underline-offset-2">Help desk</Link> : null}
        </p>
      </div>
    </Card>
  );
}
