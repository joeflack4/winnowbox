import { http, HttpResponse } from "msw";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { server } from "@/mocks/server";
import { ApiError, api, setCsrfToken, setNetworkRetryDelays, setUnauthorizedHandler } from "./client";

beforeEach(() => {
  setCsrfToken("csrf-1");
  setNetworkRetryDelays([0, 0]);
});
afterEach(() => {
  setCsrfToken(null);
  setUnauthorizedHandler(null);
});

describe("request headers", () => {
  it("sends the CSRF token and a new Idempotency-Key on every change, but not on reads", async () => {
    const seen: Record<string, string | null>[] = [];
    server.use(
      http.get("/api/ping", ({ request }) => (seen.push({ csrf: request.headers.get("x-csrf-token"), key: request.headers.get("idempotency-key") }), HttpResponse.json({}))),
      http.post("/api/ping", ({ request }) => (seen.push({ csrf: request.headers.get("x-csrf-token"), key: request.headers.get("idempotency-key") }), HttpResponse.json({}))),
    );
    await api.get("/api/ping");
    await api.post("/api/ping", { a: 1 });
    await api.post("/api/ping", { a: 1 });
    expect(seen[0]).toEqual({ csrf: null, key: null });
    expect(seen[1]?.csrf).toBe("csrf-1");
    expect(seen[1]?.key).toMatch(/^[0-9a-f-]{36}$/);
    expect(seen[2]?.key).not.toBe(seen[1]?.key);
  });

  it("leaves the key off when asked (login, logout)", async () => {
    let key: string | null = "x";
    server.use(http.post("/api/logout", ({ request }) => ((key = request.headers.get("idempotency-key")), new HttpResponse(null, { status: 204 }))));
    await api.post("/api/logout", undefined, { idempotent: false });
    expect(key).toBeNull();
  });

  it("uses the key the caller gives", async () => {
    let key: string | null = null;
    server.use(http.post("/api/ping", ({ request }) => ((key = request.headers.get("idempotency-key")), HttpResponse.json({}))));
    await api.post("/api/ping", {}, { idempotencyKey: "click-1" });
    expect(key).toBe("click-1");
  });
});

describe("network errors", () => {
  it("retries the same request with the SAME Idempotency-Key", async () => {
    const keys: (string | null)[] = [];
    let calls = 0;
    server.use(
      http.post("/api/ping", ({ request }) => {
        keys.push(request.headers.get("idempotency-key"));
        calls += 1;
        return calls < 3 ? HttpResponse.error() : HttpResponse.json({ done: true });
      }),
    );
    await expect(api.post("/api/ping", { a: 1 })).resolves.toEqual({ done: true });
    expect(keys).toHaveLength(3);
    expect(new Set(keys).size).toBe(1);
  });

  it("gives up after the retries with a network error", async () => {
    server.use(http.post("/api/ping", () => HttpResponse.error()));
    await expect(api.post("/api/ping", {})).rejects.toMatchObject({ code: "network" });
  });

  it("does not retry an HTTP error", async () => {
    let calls = 0;
    server.use(http.post("/api/ping", () => ((calls += 1), HttpResponse.json({ error: { code: "internal_error", message: "boom" } }, { status: 500 }))));
    await expect(api.post("/api/ping", {})).rejects.toMatchObject({ status: 500, code: "internal_error", message: "boom" });
    expect(calls).toBe(1);
  });
});

describe("errors", () => {
  it("reads the error body and Retry-After", async () => {
    server.use(
      http.post("/api/ping", () =>
        HttpResponse.json({ error: { code: "rate_limited", message: "Slow down" } }, { status: 429, headers: { "Retry-After": "120" } }),
      ),
    );
    const error = await api.post("/api/ping", {}).catch((e: unknown) => e);
    expect(error).toBeInstanceOf(ApiError);
    expect(error).toMatchObject({ status: 429, code: "rate_limited", retryAfter: 120 });
  });

  it("calls the unauthorized handler on 401, except for the session route", async () => {
    const handler = vi.fn();
    setUnauthorizedHandler(handler);
    const unauthorized = () => HttpResponse.json({ error: { code: "unauthorized", message: "Sign in" } }, { status: 401 });
    server.use(http.get("/api/inbox", unauthorized), http.get("/api/session", unauthorized));
    await expect(api.get("/api/inbox")).rejects.toMatchObject({ status: 401 });
    expect(handler).toHaveBeenCalledTimes(1);
    await expect(api.get("/api/session")).rejects.toMatchObject({ status: 401 });
    expect(handler).toHaveBeenCalledTimes(1);
  });

  it("does not treat a wrong password as signed out, and does treat a temporary password that way", async () => {
    const handler = vi.fn();
    setUnauthorizedHandler(handler);
    const answer = (status: number, code: string) => () => HttpResponse.json({ error: { code, message: "No" } }, { status });
    server.use(http.post("/api/account/password", answer(401, "invalid_credentials")), http.get("/api/inbox", answer(403, "password_change_required")));
    await expect(api.post("/api/account/password", {}, { idempotent: false })).rejects.toMatchObject({ code: "invalid_credentials" });
    expect(handler).not.toHaveBeenCalled();
    await expect(api.get("/api/inbox")).rejects.toMatchObject({ status: 403 });
    expect(handler).toHaveBeenCalledTimes(1);
  });

  it("copes with a non-JSON error", async () => {
    server.use(http.get("/api/ping", () => new HttpResponse("oops", { status: 503 })));
    await expect(api.get("/api/ping")).rejects.toMatchObject({ status: 503, code: "unknown" });
  });
});
