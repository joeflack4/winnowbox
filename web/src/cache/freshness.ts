import type { QueryClient } from "@tanstack/react-query";
import { queryKeys } from "@/api/keys";
import type { Inbox, ThreadDetail } from "@/api/models";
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

/** Sync now, or wait for the sync that is running. */
export async function syncNow(): Promise<void> {
  await syncer?.();
}

/** A sync just finished. */
export function synced(): void {
  lastSync = Date.now();
}

/** Whether the inbox shows a newer message than the loaded copy of this email has. */
function outdated(client: QueryClient, id: string): boolean {
  const row = client.getQueryData<Inbox>(queryKeys.inbox)?.threads[id];
  const detail = client.getQueryData<ThreadDetail>(queryKeys.thread(id));
  return row !== undefined && detail !== undefined && Date.parse(row.last_date) > Date.parse(detail.last_date);
}

/** After a sync: read again the loaded emails that got a newer message. An open one shows it at once. */
export function reloadOutdated(client: QueryClient): void {
  for (const query of client.getQueryCache().findAll({ queryKey: [queryKeys.thread("")[0]] })) {
    const id = query.queryKey[1] as string;
    if (outdated(client, id)) void client.invalidateQueries({ queryKey: queryKeys.thread(id) });
  }
}

/** Load the newest message of an open email whose copy is behind. Answers whether somebody else wrote it. */
async function hasUnseenMessage(client: QueryClient, id: string): Promise<boolean> {
  if (!outdated(client, id)) return false;
  await client.refetchQueries({ queryKey: queryKeys.thread(id) });
  const messages = client.getQueryData<ThreadDetail>(queryKeys.thread(id))?.messages ?? [];
  return messages.length > 0 && !messages.reduce((a, b) => (Date.parse(b.date) >= Date.parse(a.date) ? b : a)).from_owner;
}

const stopped = (subject: string) =>
  new Error(`A new message arrived in “${subject.trim() || "(no subject)"}”. Nothing was changed. Have a look, then try again.`);

export async function checkForNewer(client: QueryClient, threadIds: readonly string[]): Promise<void> {
  const minutes = getCacheSettings().checkBeforeMinutes;
  const before = client.getQueryData<Inbox>(queryKeys.inbox);
  if (!syncer || minutes === 0 || !before) return;
  for (const id of threadIds) if (await hasUnseenMessage(client, id)) throw stopped(before.threads[id]!.subject);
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
  if (changed.length === 1) throw stopped(before.threads[changed[0]!]!.subject);
  throw new Error(`New messages arrived in ${changed.length} of these emails. Nothing was changed. Have a look, then try again.`);
}
