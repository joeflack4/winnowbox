// The shared test fixture: a fresh, signed-in app for every test, the test hooks, and the console guard.
//
// - Every test starts from `POST /api/test/reset` (demo mailbox, seeded settings, no runs, real clock) and a
//   signed-in browser. Tests that want to start signed out set `test.use({ signedIn: false })`.
// - The test hooks are only for setup, time, failures and new mail. Everything the owner does goes through the UI.
// - The guard fails ANY test that sees a console error, an uncaught page error, a Content-Security-Policy
//   violation, or a request that the page made to another host. A test that provokes an error on purpose says
//   so with `allowConsole(pattern)`.
import { expect as baseExpect, test as base, type APIRequestContext, type Page, type Route } from "@playwright/test";

/** The browser's console line for a failed request, for `allowConsole`: `httpError(502, "/api/threads/archive")`. */
export function httpError(status: number, path: string): RegExp {
  return new RegExp(`status of ${status} \\([^)]*\\) @ .*${path.replace(/[.*+?^${}()|[\]\\/]/g, "\\$&")}$`);
}

export const PASSWORD = process.env.E2E_PASSWORD ?? "";
export const EMAIL = "owner@example.com";
/** The stand-in for Google (fake_google.py). */
export const GOOGLE_URL = `http://127.0.0.1:${process.env.E2E_GOOGLE_PORT}`;

type GmailOp =
  | "profile" | "list_labels" | "create_label" | "rename_label" | "delete_label" | "list_inbox_thread_ids"
  | "get_thread" | "get_message" | "modify_thread" | "trash_thread" | "send" | "history_since";
type GmailFailure = "auth" | "rate_limited" | "not_found" | "unavailable" | "label_exists" | "history_expired";

export interface Posting { number: number; title: string; company?: string; url: string }
export interface RunSummary { id: string; action_id: string | null; kind: string; status: string; thread_ids: string[] }

/** The test hooks of guide 13.8, as functions. */
export class Hooks {
  constructor(private readonly api: APIRequestContext) {}

  private async post(path: string, data?: unknown): Promise<unknown> {
    const response = await this.api.post(path, { data: data ?? {} });
    if (!response.ok()) throw new Error(`${path} answered ${response.status()}`);
    return response.status() === 204 ? null : response.json();
  }

  reset = () => this.post("/api/test/reset");
  /** The next call of this Gmail operation fails once. */
  failNext = (op: GmailOp, error: GmailFailure = "unavailable") => this.post("/api/test/gmail/fail-next", { op, error });
  /** New mail (or a new reply). Unknown `thread_id` makes a new inbox thread. */
  addMessage = (args: { thread_id: string; from_owner: boolean; text: string; subject?: string; label_names?: string[] }) =>
    this.post("/api/test/gmail/add-message", args) as Promise<{ thread_id: string; message_id: string }>;
  /** Report a run's result as the Claude session would. */
  completeRun = (run_id: string, extra: { status?: string; result?: unknown; question?: string; postings?: Posting[] } = {}) =>
    this.post("/api/test/runner/complete", { run_id, ...extra });
  /** Offer the hosted AI, answered by a stand-in, until the next reset. */
  hostedAi = () => this.post("/api/test/hosted-ai");
  setClock = (now: string | null) => this.post("/api/test/clock", { now });
  /** Stop the demo runner finishing by itself (its delay is worked out from the clock), so a test decides when. */
  freezeClock = () => this.setClock(new Date().toISOString());
  /** Runs still in flight, as the signed-in owner's session sees them. */
  async activeRuns(session: APIRequestContext): Promise<RunSummary[]> {
    const response = await session.get("/api/runs?active=true");
    return (await response.json()) as RunSummary[];
  }
}

export interface Held {
  release: () => Promise<void>;
  /** How many matching requests have been held so far. */
  seen: () => number;
}

interface Guard {
  allowed: RegExp[];
}

interface Fixtures {
  /** False for the login tests: the browser starts with no session. */
  signedIn: boolean;
  /** Other origins the page may visit: only the stand-in for Google, and only where a test says so. */
  otherOrigins: string[];
  hooks: Hooks;
  guard: Guard;
  /** Declare a console error that this test provokes on purpose (matched against "text @ url"). */
  allowConsole: (pattern: RegExp) => void;
  /**
   * Hold a request until `release()`. With stage "request" (default) the server has not seen it meanwhile; with
   * "response" the server has already done the work and the page has not yet heard the answer.
   */
  holdRequest: (urlPattern: RegExp, options?: { method?: string; stage?: "request" | "response" }) => Promise<Held>;
}

interface Collected {
  console: string[];
  errors: string[];
  foreign: string[];
}

function collect(page: Page, origin: string, others: string[]): Collected {
  const found: Collected = { console: [], errors: [], foreign: [] };
  page.on("console", (message) => {
    if (message.type() === "error") found.console.push(`${message.text()} @ ${message.location().url}`);
  });
  page.on("pageerror", (error) => found.errors.push(error.message));
  page.on("request", (request) => {
    const url = request.url();
    if (!url.startsWith(origin) && !others.some((other) => url.startsWith(other)) && !url.startsWith("data:") && !url.startsWith("blob:")) found.foreign.push(url);
  });
  return found;
}

export const test = base.extend<Fixtures>({
  signedIn: [true, { option: true }],
  otherOrigins: [[], { option: true }],

  hooks: async ({ playwright, baseURL }, use) => {
    const api = await playwright.request.newContext({ baseURL });
    const hooks = new Hooks(api);
    await hooks.reset();
    await use(hooks);
    await api.dispose();
  },

  guard: async ({ signedIn }, use) => {
    // A signed-out visitor's first request, GET /api/session, is answered 401 and logged by the browser.
    await use({ allowed: signedIn ? [] : [httpError(401, "/api/session")] });
  },

  allowConsole: async ({ guard }, use) => {
    await use((pattern) => guard.allowed.push(pattern));
  },

  page: async ({ page, hooks, guard, baseURL, signedIn, context, otherOrigins }, use) => {
    void hooks; // resets the app before the browser signs in
    const origin = new URL(baseURL ?? "").origin;
    if (signedIn) {
      const response = await context.request.post("/api/login", { data: { email: EMAIL, password: PASSWORD }, headers: { Origin: origin } });
      if (response.status() !== 204) throw new Error(`sign-in failed with ${response.status()}`);
    }
    await page.addInitScript(() => {
      const store = window as unknown as { __csp: string[] };
      store.__csp = [];
      document.addEventListener("securitypolicyviolation", (event) => {
        store.__csp.push(`${event.violatedDirective} ${event.blockedURI}`);
      });
    });
    const found = collect(page, origin, otherOrigins);

    await use(page);

    let violations: string[] = [];
    try {
      violations = await page.evaluate(() => (window as unknown as { __csp?: string[] }).__csp ?? []);
    } catch {
      // the page is already closed; a policy problem would also have been logged as a console error
    }
    const unexpected = found.console.filter((line) => !guard.allowed.some((pattern) => pattern.test(line)));
    baseExpect.soft(unexpected, "console errors").toEqual([]);
    baseExpect.soft(found.errors, "uncaught page errors").toEqual([]);
    baseExpect.soft(violations, "Content-Security-Policy violations").toEqual([]);
    baseExpect.soft(found.foreign, "requests to other hosts").toEqual([]);
  },

  holdRequest: async ({ page }, use) => {
    const patterns: RegExp[] = [];
    await use(async (urlPattern, { method = "POST", stage = "request" } = {}) => {
      const held: (() => Promise<void>)[] = [];
      let count = 0;
      let open = false;
      patterns.push(urlPattern);
      await page.route(urlPattern, async (route: Route) => {
        if (route.request().method() !== method || open) return route.continue();
        if (stage === "request") {
          count += 1;
          held.push(() => route.continue());
        } else {
          const response = await route.fetch();
          count += 1;
          held.push(() => route.fulfill({ response }));
        }
      });
      return {
        seen: () => count,
        release: async () => {
          open = true;
          for (const go of held.splice(0)) await go();
        },
      };
    });
    for (const pattern of patterns) await page.unroute(pattern).catch(() => undefined);
  },
});

export const expect = baseExpect;
