import { useSettings } from "@/api/hooks";
import { useUpdateSettings } from "@/features/settings/hooks";
import { useHelpEnabled } from "./api";
import { LOOK, ServiceElement } from "./ServiceElement";

/** The robot at the bottom right, where this copy has a help assistant and the person hasn't switched it off. */
export function HelpRobot() {
  const enabled = useHelpEnabled();
  const on = useSettings().data?.help_assistant;
  const update = useUpdateSettings();
  if (!enabled || !on) return null;
  return (
    <ServiceElement
      tag="multipaas-help"
      script="widget"
      attributes={LOOK}
      onHide={() => void update.mutateAsync({ help_assistant: false }).catch(() => undefined)}
    />
  );
}
