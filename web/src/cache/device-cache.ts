import type { QueryClient } from "@tanstack/react-query";
import { ApiError, api, newIdempotencyKey } from "@/api/client";
import { queryKeys } from "@/api/keys";
import type { Inbox, SessionInfo, ThreadDetail } from "@/api/models";
import { canSave, dropThreadsExcept, erase, readPages, readThread, trimThreads, writePages, writeThread } from "./db";
import { getCacheSettings, subscribeCacheSettings, type Keep } from "./settings";

/**
 * Mail kept in this browser, so the app opens with what it showed last and an email opens at once. It is filled
 * only from answers the page got anyway (and from `saveAhead`), and nothing here is sent anywhere.
 *
 * Whose mail it is: records carry the person's email address, and are written only after the server has said in
 * this page view who is signed in. Signing out, a 401, or another person signing in erases everything.
 *
 * Every erase changes the *epoch*, which all tabs share. A save carries the epoch its data arrived in and is
 * dropped when that has passed, and after an erase a tab saves again only once the server has said anew who is
 * signed in. So no tab can bring erased mail back, or save one person's mail for another.
 */
const SESSION_KEY = "winnowbox:last-session";
const EPOCH_KEY = "winnowbox:mail-epoch";
/** The page may be drawn before the server has said who is signed in for this long after it last did. */
const TRUST_SESSION_MS = 3 * 24 * 60 * 60_000;
const SAVE_DELAY_MS = 400;
const AHEAD_PAUSE_MS = 400;

/** The lists that are saved, by the first part of their query key. */
const SAVED_PAGES: ReadonlySet<string> = new Set([
  queryKeys.inbox[0],
  queryKeys.checkpoint[0],
  queryKeys.labels[0],
  queryKeys.actions[0],
  queryKeys.settings[0],
]);

let restoredFor: string | null = null;
/** The epoch in which the server last said who is signed in. */
let confirmedIn: string | null = null;
/** What was put on the page from saved mail: not news, so not saved again. */
const restored = new WeakSet<object>();

const megabytes = (mb: number) => mb * 1024 * 1024;

export function mailEpoch(): string {
  try {
    return window.localStorage.getItem(EPOCH_KEY) ?? "";
  } catch {
    return "";
  }
}

/** The server said who is signed in. `epoch` is the one in which it was asked. */
export function sessionConfirmed(epoch: string): void {
  confirmedIn = epoch;
}

function verifiedUser(client: QueryClient): string | null {
  const session = client.getQueryState<SessionInfo>(queryKeys.session);
  return session?.status === "success" && confirmedIn === mailEpoch() ? (session.data?.user.email ?? null) : null;
}

/** Whether data that arrives now may still be saved later: nothing was erased and the choice is the same. */
function saveGuard(): () => boolean {
  const epoch = mailEpoch();
  const { keep } = getCacheSettings();
  return () => epoch === mailEpoch() && keep === getCacheSettings().keep;
}

/** Drop every opened email: from memory (open ones are asked for again) and from this device. */
export async function forgetSavedThreads(client: QueryClient): Promise<void> {
  const user = verifiedUser(client) ?? lastSession()?.user.email;
  client.removeQueries({ queryKey: [queryKeys.thread("")[0]], type: "inactive" });
  if (user) await dropThreadsExcept(user, new Set());
}

// ---- who was signed in -----------------------------------------------------------------------

/** The person the server last confirmed here, without the CSRF token: enough to draw the page while asking again. */
export function lastSession(): SessionInfo | undefined {
  if (getCacheSettings().keep === "nothing" || !canSave()) return undefined;
  try {
    const saved = JSON.parse(window.localStorage.getItem(SESSION_KEY) ?? "null") as { at: number; session: SessionInfo } | null;
    const age = saved ? Date.now() - saved.at : -1;
    return saved && age >= 0 && age < TRUST_SESSION_MS ? saved.session : undefined;
  } catch {
    return undefined;
  }
}

function rememberSession(session: SessionInfo): void {
  if (getCacheSettings().keep === "nothing" || !canSave() || session.user.must_change_password) return;
  try {
    window.localStorage.setItem(SESSION_KEY, JSON.stringify({ at: Date.now(), session: { ...session, csrf_token: "" } }));
  } catch {
    // storage blocked: the next visit waits for the server
  }
}

/** Erase all mail saved in this browser. Called on sign-out, on a 401, for another person, and by the button. */
export async function eraseSavedMail(): Promise<void> {
  restoredFor = null;
  try {
    window.localStorage.setItem(EPOCH_KEY, newIdempotencyKey());
    window.localStorage.removeItem(SESSION_KEY);
  } catch {
    // storage blocked: nothing was saved
  }
  await erase();
}

// ---- lists -----------------------------------------------------------------------------------

/** What may be saved of the inbox. Runs go stale at once, and the organize text is email text. */
export function savedInbox(inbox: Inbox, keep: Keep): Inbox {
  if (keep === "contents") return { ...inbox, active_runs: [] };
  const threads = Object.fromEntries(
    Object.entries(inbox.threads).map(([id, { organize_text: _text, ...thread }]) => [id, thread]),
  );
  return { ...inbox, active_runs: [], threads };
}

/** Put the saved lists on the page. An answer that has already arrived is never replaced. */
async function restore(client: QueryClient, user: string): Promise<void> {
  if (restoredFor === user || getCacheSettings().keep === "nothing") return;
  restoredFor = user;
  const wanted = saveGuard();
  for (const page of await readPages(user)) {
    if (!wanted()) return;
    if (client.getQueryData([page.name]) !== undefined) continue;
    if (typeof page.value === "object" && page.value !== null) restored.add(page.value);
    client.setQueryData([page.name], page.value, { updatedAt: 0 }); // always old, so the server is asked too
  }
}

// ---- opened emails ---------------------------------------------------------------------------

function saveThread(user: string, detail: ThreadDetail, makeRoom: boolean, wanted: () => boolean): Promise<boolean> {
  const { keep, maxMb } = getCacheSettings();
  if (keep !== "contents") return Promise.resolve(false);
  const now = Date.now();
  return writeThread(
    { user, id: detail.id, savedAt: now, usedAt: now, value: detail },
    { maxBytes: megabytes(maxMb), makeRoom },
    wanted,
  );
}

/** Put the saved copy of an email on the page, unless the page has a newer one. */
export async function restoreThread(client: QueryClient, id: string): Promise<void> {
  const user = verifiedUser(client) ?? lastSession()?.user.email;
  if (!user || getCacheSettings().keep !== "contents") return;
  const wanted = saveGuard();
  const saved = await readThread(user, id);
  if (!saved || !wanted() || client.getQueryData(queryKeys.thread(id)) !== undefined) return;
  client.setQueryData(queryKeys.thread(id), saved.value, { updatedAt: saved.savedAt });
}

const pause = (ms: number) => new Promise((resolve) => setTimeout(resolve, ms));
let savingAhead = false;

/** After a sync: save the newest emails that aren't saved yet, one at a time and gently. Stops at any problem. */
export async function saveAhead(client: QueryClient): Promise<void> {
  const { keep, ahead } = getCacheSettings();
  const user = verifiedUser(client);
  const inbox = client.getQueryData<Inbox>(queryKeys.inbox);
  if (savingAhead || keep !== "contents" || !user || !inbox || !canSave()) return;
  savingAhead = true;
  const wanted = saveGuard();
  try {
    const newest = Object.values(inbox.threads)
      .sort((a, b) => b.last_date.localeCompare(a.last_date))
      .slice(0, ahead);
    for (const thread of newest) {
      const saved = (await readThread(user, thread.id))?.value as ThreadDetail | undefined;
      if (saved?.last_date === thread.last_date) continue;
      if (!wanted() || document.visibilityState === "hidden") return;
      const detail = await api.get<ThreadDetail>(`/api/threads/${encodeURIComponent(thread.id)}`);
      if (verifiedUser(client) !== user || !(await saveThread(user, detail, false, wanted))) return;
      await pause(AHEAD_PAUSE_MS);
    }
  } catch {
    // Gmail is busy or the connection is gone: the next sync tries again
  } finally {
    savingAhead = false;
  }
}

// ---- wiring ----------------------------------------------------------------------------------

/** Keep `client` and the saved mail in step. Called once, when the client is made. */
export function attachDeviceCache(client: QueryClient): void {
  if (!canSave()) return;
  const waiting = new Set<string>();
  let wanted = saveGuard();
  let timer: ReturnType<typeof setTimeout> | null = null;

  const flush = async () => {
    timer = null;
    if (!wanted()) return waiting.clear();
    const user = verifiedUser(client);
    const { keep } = getCacheSettings();
    if (!user || keep === "nothing") return; // not confirmed yet: saved once the session is
    const pages = new Map<string, unknown>();
    for (const name of waiting) {
      const value = client.getQueryData([name]);
      if (value !== undefined) pages.set(name, name === queryKeys.inbox[0] ? savedInbox(value as Inbox, keep) : value);
    }
    waiting.clear();
    const still = wanted;
    await writePages(user, pages, still);
    const inbox = pages.get(queryKeys.inbox[0]) as Inbox | undefined;
    if (inbox?.complete && still()) await dropThreadsExcept(user, new Set(Object.keys(inbox.threads)));
  };
  /** Save these lists soon. Ones that waited since before an erase are dropped, not saved with them. */
  const save = (names: Iterable<string>) => {
    if (!wanted()) waiting.clear();
    if (waiting.size === 0) wanted = saveGuard();
    for (const name of names) waiting.add(name);
    timer ??= setTimeout(() => void flush(), SAVE_DELAY_MS);
  };
  const askWhoIsSignedIn = () => void client.invalidateQueries({ queryKey: queryKeys.session });

  client.getQueryCache().subscribe((event) => {
    if (event.type !== "updated") return;
    const [name] = event.query.queryKey as readonly unknown[];
    if (name === queryKeys.session[0]) {
      if (event.action.type === "success") {
        const session = event.query.state.data as SessionInfo;
        rememberSession(session);
        void restore(client, session.user.email);
        save([]);
      } else if (event.action.type === "error" && event.action.error instanceof ApiError && event.action.error.status === 401) {
        void eraseSavedMail();
      }
      return;
    }
    if (event.action.type !== "success") return;
    if (typeof name === "string" && SAVED_PAGES.has(name)) {
      const data = event.query.state.data;
      if (typeof data !== "object" || data === null || !restored.has(data)) save([name]);
    } else if (name === queryKeys.thread("")[0] && !event.action.manual) {
      const user = verifiedUser(client);
      if (user) void saveThread(user, event.query.state.data as ThreadDetail, true, saveGuard());
    }
  });

  let before = getCacheSettings();
  subscribeCacheSettings(() => {
    const now = getCacheSettings();
    const user = verifiedUser(client);
    if (now.keep !== before.keep) {
      // Choosing less erases first, so that nothing of the old choice is left, and then saves what is still chosen.
      const less = now.keep === "nothing" || before.keep === "contents";
      void (less ? eraseSavedMail() : Promise.resolve()).then(() => {
        if (now.keep === "nothing") return;
        save(SAVED_PAGES);
        askWhoIsSignedIn();
      });
    } else if (now.maxMb < before.maxMb && user) void trimThreads(user, megabytes(now.maxMb));
    before = now;
  });

  window.addEventListener("storage", (event) => {
    if (event.key === EPOCH_KEY) askWhoIsSignedIn(); // another tab erased: signed out, or somebody else is here now
  });

  const last = lastSession();
  if (last) void restore(client, last.user.email);
}
