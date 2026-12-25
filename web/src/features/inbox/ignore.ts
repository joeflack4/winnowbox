import { useState } from "react";
import { api } from "@/api/client";
import type { Label } from "@/api/models";
import { useChangeLabels, useCreateLabel } from "@/api/mutations";

/** The Gmail label of an ignored email (the server knows the same name). */
export const IGNORED_LABEL = "ignored";

export const isIgnoredLabel = (label: Label) => label.name.toLowerCase() === IGNORED_LABEL;

/** Whether this email carries the ignored label. */
export const isIgnored = (labelIds: readonly string[], labels: readonly Label[]) =>
  labels.some((label) => isIgnoredLabel(label) && labelIds.includes(label.id));

/** Ignore and stop ignoring: an ordinary label change, making the label the first time. */
export function useIgnore(labels: readonly Label[]) {
  const change = useChangeLabels();
  const create = useCreateLabel();
  const [busy, setBusy] = useState(false);

  const labelId = async () => {
    const found =
      labels.find(isIgnoredLabel) ?? (await api.get<Label[]>("/api/labels")).find(isIgnoredLabel);
    return found?.id ?? (await create.mutateAsync({ name: IGNORED_LABEL })).id;
  };

  const ignore = async (threadIds: string[]) => {
    setBusy(true);
    try {
      return await change.mutateAsync({ thread_ids: threadIds, add: [await labelId()], remove: [] });
    } finally {
      setBusy(false);
    }
  };

  const stopIgnoring = (threadIds: string[]) =>
    change.mutateAsync({ thread_ids: threadIds, add: [], remove: labels.filter(isIgnoredLabel).map((label) => label.id) });

  return { ignore, stopIgnoring, busy };
}
