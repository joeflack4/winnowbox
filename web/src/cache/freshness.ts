import type { QueryClient } from "@tanstack/react-query";
import { queryKeys } from "@/api/keys";
import type { Inbox } from "@/api/models";
import { getCacheSettings } from "./settings";

/**
 * A change must not be made on an old picture of an email. When the last sync is older than the person chose,
 * a change syncs first, and stops if the email got a new message they have not seen.
 */
let syncer: (() => Promise<void>) | null = null;
let lastSync = 0;

/** The sync provider says how to sync. Without one (no inbox) nothing is checked. */
export function setSyncer(next: (() => Promise<void>) | null): void {
  syncer = next;
}

/** A sync just finished. */
export function synced(): void {
  lastSync = Date.now();
}

export async function checkForNewer(client: QueryClient, threadIds: readonly string[]): Promise<void> {
  const minutes = getCacheSettings().checkBeforeMinutes;
  const before = client.getQueryData<Inbox>(queryKeys.inbox);
  if (!syncer || minutes === 0 || !before) return;
  const at = Math.max(lastSync, Date.parse(before.synced_at ?? "") || 0);
  if (Date.now() - at < minutes * 60_000) return;
  await syncer(); // says so itself when it fails; the server still checks the change with Gmail
  const after = client.getQueryData<Inbox>(queryKeys.inbox);
  const changed = threadIds.filter((id) => {
    const [was, is] = [before.threads[id], after?.threads[id]];
    return was && is && was.last_date !== is.last_date;
  });
  if (changed.length === 0) return;
  changed.forEach((id) => void client.invalidateQueries({ queryKey: queryKeys.thread(id) }));
  const subject = before.threads[changed[0]!]!.subject.trim() || "(no subject)";
  throw new Error(
    changed.length === 1
      ? `A new message arrived in “${subject}”. Nothing was changed. Have a look, then try again.`
      : `New messages arrived in ${changed.length} of these emails. Nothing was changed. Have a look, then try again.`,
  );
}
