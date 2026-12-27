import { Navigate } from "react-router-dom";
import { useSession } from "@/api/hooks";
import { useHelpEnabled } from "./api";
import { LOOK, ServiceElement } from "./ServiceElement";

const DESK = { ...LOOK, staff: "owner" };

/** The owner's help desk: draft replies, see whether the drafts help, and which questions no page answers. */
export function HelpDeskPage() {
  const owner = useSession().data?.user.is_owner;
  const enabled = useHelpEnabled();
  if (owner === false || enabled === false) return <Navigate to="/" replace />;
  return (
    <div className="pb-10">
      <p className="mb-4 max-w-prose text-sm text-muted">
        Nothing is sent by itself. What you type here goes to the help service, so leave out names, addresses and anything else private.
      </p>
      {owner && enabled ? <ServiceElement tag="multipaas-help-desk" script="desk" attributes={DESK} /> : null}
    </div>
  );
}
