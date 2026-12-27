import { useMemo } from "react";
import { Navigate, useParams } from "react-router-dom";
import { PageHeader } from "@/features/settings/parts";
import { useHelpEnabled } from "./api";
import { LOOK, ServiceElement } from "./ServiceElement";

/** The documentation the assistant answers from: contents, search and one page at a time. */
export function HelpPage() {
  const { slug = "", anchor = "" } = useParams();
  const enabled = useHelpEnabled();
  const attributes = useMemo(() => ({ ...LOOK, article: slug, anchor }), [slug, anchor]);
  if (enabled === false) return <Navigate to="/" replace />;
  return (
    <div className="pb-10">
      <PageHeader title="Help" intro="How to use Winnowbox. The help assistant answers from these pages." />
      {enabled ? <ServiceElement tag="multipaas-help-pages" script="pages" attributes={attributes} /> : null}
    </div>
  );
}
