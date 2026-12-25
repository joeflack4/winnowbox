/**
 * The saved mail, in this browser's IndexedDB. Every function fails softly: with no IndexedDB, or a full or
 * blocked one, nothing is saved and the app works as if saving were off.
 */
const DB_NAME = "winnowbox-mail";
const PAGES = "pages";
const THREADS = "threads";
const BY_USE = "by-use";
const OPEN_TIMEOUT_MS = 3000;

/** The lists a page is drawn from (inbox, labels, actions, settings), one record for each. */
interface PageRecord {
  user: string;
  name: string;
  savedAt: number;
  bytes: number;
  value: unknown;
}

export interface ThreadRecord {
  user: string;
  id: string;
  savedAt: number;
  usedAt: number;
  bytes: number;
  value: unknown;
}

export interface Usage {
  bytes: number;
  threads: number;
}

let opening: Promise<IDBDatabase> | null = null;

function open(): Promise<IDBDatabase> {
  opening ??= new Promise<IDBDatabase>((resolve, reject) => {
    const request = indexedDB.open(DB_NAME, 1);
    request.onupgradeneeded = () => {
      const db = request.result;
      db.createObjectStore(PAGES, { keyPath: ["user", "name"] });
      // Everything the size limit needs is in the index key, so adding up never reads the mail itself.
      db.createObjectStore(THREADS, { keyPath: ["user", "id"] }).createIndex(BY_USE, ["user", "usedAt", "bytes", "id"]);
    };
    request.onsuccess = () => {
      request.result.onversionchange = () => request.result.close();
      request.result.onclose = () => (opening = null);
      resolve(request.result);
    };
    request.onerror = () => reject(request.error ?? new Error("IndexedDB unavailable"));
  }).catch((error: unknown) => {
    opening = null;
    throw error;
  });
  return opening;
}

export function canSave(): boolean {
  return typeof indexedDB !== "undefined";
}

/** Run one transaction. `work` starts the requests; the result is read once they are all committed. */
async function run<T>(mode: IDBTransactionMode, fallback: T, work: (tx: IDBTransaction) => () => T): Promise<T> {
  if (!canSave()) return fallback;
  try {
    const db = await Promise.race([
      open(),
      new Promise<never>((_, reject) => setTimeout(() => reject(new Error("IndexedDB does not answer")), OPEN_TIMEOUT_MS)),
    ]);
    return await new Promise<T>((resolve, reject) => {
      const tx = db.transaction([PAGES, THREADS], mode);
      const result = work(tx);
      tx.oncomplete = () => resolve(result());
      tx.onabort = tx.onerror = () => reject(tx.error ?? new Error("IndexedDB failed"));
    });
  } catch {
    return fallback;
  }
}

const ofUser = (user: string) => IDBKeyRange.bound([user], [user, []]);

export function sizeOf(value: unknown): number {
  return new Blob([JSON.stringify(value)]).size;
}

export function readPages(user: string): Promise<{ name: string; savedAt: number; value: unknown }[]> {
  return run("readonly", [], (tx) => {
    const request = tx.objectStore(PAGES).getAll(ofUser(user)) as IDBRequest<PageRecord[]>;
    return () => request.result;
  });
}

export function writePages(user: string, pages: ReadonlyMap<string, { value: unknown; savedAt: number }>, stillWanted: () => boolean): Promise<boolean> {
  return run("readwrite", false, (tx) => {
    if (stillWanted()) {
      for (const [name, { value, savedAt }] of pages) {
        tx.objectStore(PAGES).put({ user, name, value, savedAt, bytes: sizeOf(value) } satisfies PageRecord);
      }
    }
    return () => true;
  });
}

export function readThread(user: string, id: string): Promise<ThreadRecord | null> {
  return run<ThreadRecord | null>("readwrite", null, (tx) => {
    const store = tx.objectStore(THREADS);
    const request = store.get([user, id]) as IDBRequest<ThreadRecord | undefined>;
    request.onsuccess = () => {
      if (request.result) store.put({ ...request.result, usedAt: Date.now() });
    };
    return () => request.result ?? null;
  });
}

/**
 * Save one opened email. Over the limit, the ones not used for longest go first; with `makeRoom` false it is
 * not saved instead. Answers whether it was saved.
 */
export function writeThread(
  record: Omit<ThreadRecord, "bytes">,
  limits: { maxBytes: number; makeRoom: boolean },
  stillWanted: () => boolean,
): Promise<boolean> {
  const bytes = sizeOf(record.value);
  if (bytes > limits.maxBytes) return Promise.resolve(false);
  return run("readwrite", false, (tx) => {
    const store = tx.objectStore(THREADS);
    const oldest: { id: string; bytes: number }[] = [];
    let total = bytes;
    let saved = false;
    const cursor = store.index(BY_USE).openKeyCursor(ofUser(record.user));
    cursor.onsuccess = () => {
      const at = cursor.result;
      if (at) {
        const [, , size, id] = at.key as [string, number, number, string];
        if (id !== record.id) {
          oldest.push({ id, bytes: size });
          total += size;
        }
        at.continue();
        return;
      }
      if (!stillWanted() || (total > limits.maxBytes && !limits.makeRoom)) return;
      for (const old of oldest) {
        if (total <= limits.maxBytes) break;
        store.delete([record.user, old.id]);
        total -= old.bytes;
      }
      store.put({ ...record, bytes });
      saved = true;
    };
    return () => saved;
  });
}

/** Drop saved emails until they fit in `maxBytes`, the ones not used for longest first. */
export function trimThreads(user: string, maxBytes: number): Promise<void> {
  return run<void>("readwrite", undefined, (tx) => {
    const store = tx.objectStore(THREADS);
    let total = 0;
    const cursor = store.index(BY_USE).openKeyCursor(ofUser(user), "prev"); // newest use first: keep while it fits
    cursor.onsuccess = () => {
      const at = cursor.result;
      if (!at) return;
      const [, , size, id] = at.key as [string, number, number, string];
      total += size;
      if (total > maxBytes) store.delete([user, id]);
      at.continue();
    };
    return () => undefined;
  });
}

/** Which emails are saved, and the ones that are not in `keep` are dropped (they left the inbox). */
export function dropThreadsExcept(user: string, keep: ReadonlySet<string>): Promise<void> {
  return run<void>("readwrite", undefined, (tx) => {
    const store = tx.objectStore(THREADS);
    const keys = store.getAllKeys(ofUser(user)) as unknown as IDBRequest<[string, string][]>;
    keys.onsuccess = () => {
      for (const key of keys.result) if (!keep.has(key[1])) store.delete(key);
    };
    return () => undefined;
  });
}

export function usage(user: string): Promise<Usage> {
  return run<Usage>("readonly", { bytes: 0, threads: 0 }, (tx) => {
    const found: Usage = { bytes: 0, threads: 0 };
    const pages = tx.objectStore(PAGES).getAll(ofUser(user)) as IDBRequest<PageRecord[]>;
    pages.onsuccess = () => pages.result.forEach((page) => (found.bytes += page.bytes));
    const cursor = tx.objectStore(THREADS).index(BY_USE).openKeyCursor(ofUser(user));
    cursor.onsuccess = () => {
      const at = cursor.result;
      if (!at) return;
      found.bytes += (at.key as [string, number, number, string])[2];
      found.threads += 1;
      at.continue();
    };
    return () => found;
  });
}

/** Erase the saved mail of everybody in this browser. */
export function erase(): Promise<void> {
  return run<void>("readwrite", undefined, (tx) => {
    tx.objectStore(THREADS).clear();
    tx.objectStore(PAGES).clear();
    return () => undefined;
  });
}
