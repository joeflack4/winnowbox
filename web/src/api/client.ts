import type { ErrorCode } from "./models";

/** A failed API call. `code` is the server's error code, or `network` when no answer came back. */
export class ApiError extends Error {
  readonly status: number;
  readonly code: ErrorCode | "network" | "unknown";
  /** Seconds from the `Retry-After` header, when the server sent one. */
  readonly retryAfter: number | null;

  constructor(status: number, code: ApiError["code"], message: string, retryAfter: number | null = null) {
    super(message);
    this.name = "ApiError";
    this.status = status;
    this.code = code;
    this.retryAfter = retryAfter;
  }
}

type Method = "GET" | "POST" | "PUT" | "PATCH" | "DELETE";

export interface RequestOptions {
  body?: unknown;
  /**
   * The `Idempotency-Key` for this click. Leave it out for a new key. The client reuses the key
   * itself when it retries the same request after a network error.
   */
  idempotencyKey?: string;
  /** Set false for the two routes that take no key (login, logout). */
  idempotent?: boolean;
  signal?: AbortSignal;
  /** The request outlives the page (a last word as it closes). */
  keepalive?: boolean;
}

export interface ApiResult<T> {
  status: number;
  data: T;
}

let csrfToken: string | null = null;
let unauthorizedHandler: (() => void) | null = null;
let mailLoader: (() => Promise<void>) | null = null;
let sessionWaiter: (() => Promise<boolean>) | null = null;
let retryDelaysMs: number[] = [250, 750];

/** Remember the session's CSRF token; it goes on every state-changing request. */
export function setCsrfToken(token: string | null): void {
  csrfToken = token;
}

/**
 * Called when the server says the browser may not go on as it is: signed out (401), or a temporary password
 * that has to be changed first (403 `password_change_required`), or a token of another session (403
 * `csrf_failed`: somebody else signed in in another tab). A wrong password is none of these.
 */
export function setUnauthorizedHandler(handler: (() => void) | null): void {
  unauthorizedHandler = handler;
}

/**
 * How to wait for the session. The page can be drawn from saved mail before the server has answered, so a
 * change made in that moment waits for the CSRF token instead of being refused. It answers false when somebody
 * else than the page showed is signed in: then the change is not made.
 */
export function setSessionWaiter(waiter: (() => Promise<boolean>) | null): void {
  sessionWaiter = waiter;
}

/**
 * How to load the mail into a server that has just started and keeps no copy of it (`mail_not_loaded`): it refuses
 * a change before doing anything, so the change is sent again after this, once.
 */
export function setMailLoader(loader: (() => Promise<void>) | null): void {
  mailLoader = loader;
}

/** Tests shorten the pause between network retries. */
export function setNetworkRetryDelays(delays: number[]): void {
  retryDelaysMs = delays;
}

/** A fresh `Idempotency-Key`: one per user click. */
export function newIdempotencyKey(): string {
  if (typeof crypto !== "undefined" && typeof crypto.randomUUID === "function") return crypto.randomUUID();
  const hex = () => Math.floor(Math.random() * 0x10000).toString(16).padStart(4, "0");
  return `${hex()}${hex()}-${hex()}-4${hex().slice(1)}-a${hex().slice(1)}-${hex()}${hex()}${hex()}`;
}

/** Changes that are made signed out: they have no token to wait for. */
const SIGNED_OUT_PATHS = /^\/api\/(login|signup|auth)\b/;

const NO_401_HANDLER = new Set(["/api/session", "/api/login"]);

function sleep(ms: number): Promise<void> {
  return new Promise((resolve) => setTimeout(resolve, ms));
}

async function parseError(response: Response): Promise<ApiError> {
  let code: ApiError["code"] = "unknown";
  let message = `Request failed (${response.status})`;
  try {
    const body = (await response.json()) as { error?: { code?: ErrorCode; message?: string } };
    if (body.error?.code) code = body.error.code;
    if (body.error?.message) message = body.error.message;
  } catch {
    // not JSON: keep the generic message
  }
  const retry = Number(response.headers.get("Retry-After"));
  return new ApiError(response.status, code, message, Number.isFinite(retry) && retry > 0 ? retry : null);
}

async function fetchWithRetries(path: string, init: RequestInit): Promise<Response> {
  for (let attempt = 0; ; attempt++) {
    try {
      return await fetch(path, init);
    } catch (error) {
      if (init.signal?.aborted) throw error;
      const delay = retryDelaysMs[attempt];
      if (delay === undefined) throw new ApiError(0, "network", "Can't reach the server. Check your connection.");
      await sleep(delay);
    }
  }
}

/**
 * Make one API call. State-changing calls carry the CSRF token and an Idempotency-Key. A network
 * error is retried with the SAME key (the server answers a repeat with the first answer); an HTTP
 * error never is. A 401 calls the unauthorized handler.
 */
export async function request<T>(method: Method, path: string, options: RequestOptions = {}): Promise<ApiResult<T>> {
  if (method !== "GET" && !csrfToken && sessionWaiter && !SIGNED_OUT_PATHS.test(path)) {
    const same = await sessionWaiter().catch(() => true); // still without a token: the server says what is wrong
    if (!same) throw new ApiError(401, "unauthorized", "Somebody else is signed in now. Nothing was changed.");
  }
  const headers: Record<string, string> = { Accept: "application/json" };
  if (options.body !== undefined) headers["Content-Type"] = "application/json";
  if (method !== "GET") {
    if (csrfToken) headers["X-CSRF-Token"] = csrfToken;
    if (options.idempotent !== false) headers["Idempotency-Key"] = options.idempotencyKey ?? newIdempotencyKey();
  }
  const init: RequestInit = {
    method,
    headers,
    credentials: "same-origin",
    body: options.body === undefined ? undefined : JSON.stringify(options.body),
    signal: options.signal,
    keepalive: options.keepalive,
  };

  let response = await fetchWithRetries(path, init);
  let error = response.ok ? null : await parseError(response);
  if (error?.code === "mail_not_loaded" && mailLoader && method !== "GET" && path !== "/api/sync") {
    await mailLoader();
    response = await fetchWithRetries(path, init);
    error = response.ok ? null : await parseError(response);
  }

  if (error) {
    const signedOut = response.status === 401 && error.code !== "invalid_credentials" && !NO_401_HANDLER.has(path);
    if (signedOut || error.code === "password_change_required" || error.code === "csrf_failed") unauthorizedHandler?.();
    throw error;
  }
  if (response.status === 204) return { status: 204, data: undefined as T };
  return { status: response.status, data: (await response.json()) as T };
}

/** The common case: only the body of the answer. */
export const api = {
  get: async <T>(path: string, options?: Pick<RequestOptions, "signal">) => (await request<T>("GET", path, options)).data,
  post: async <T>(path: string, body?: unknown, options?: RequestOptions) =>
    (await request<T>("POST", path, { ...options, body })).data,
  put: async <T>(path: string, body?: unknown, options?: RequestOptions) =>
    (await request<T>("PUT", path, { ...options, body })).data,
  patch: async <T>(path: string, body?: unknown, options?: RequestOptions) =>
    (await request<T>("PATCH", path, { ...options, body })).data,
  delete: async <T = void>(path: string, options?: RequestOptions) => (await request<T>("DELETE", path, options)).data,
};
