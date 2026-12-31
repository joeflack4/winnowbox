import { render, screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { http, HttpResponse } from "msw";
import { createMemoryRouter, RouterProvider } from "react-router-dom";
import { axe } from "vitest-axe";
import { afterEach, beforeAll, describe, expect, it, vi } from "vitest";
import { setNetworkRetryDelays } from "@/api/client";
import { THREAD, makeRun } from "@/mocks/fixtures";
import { apiError, mockDb } from "@/mocks/handlers";
import { server } from "@/mocks/server";
import { installDomPolyfills } from "@/mocks/test-utils";
import { Providers } from "./providers";
import { routes } from "./router";

beforeAll(() => {
  installDomPolyfills();
  setNetworkRetryDelays([0]);
});
afterEach(() => vi.useRealTimers());

function renderAt(path: string) {
  const router = createMemoryRouter(routes, { initialEntries: [path] });
  const view = render(
    <Providers>
      <RouterProvider router={router} />
    </Providers>,
  );
  return { router, ...view };
}

const unauthorized = () => apiError(401, "unauthorized", "Sign in first.");

describe("signed in", () => {
  it("shows the top bar, navigation and the inbox", async () => {
    renderAt("/");
    expect(await screen.findByTestId("section-uncategorized")).toBeInTheDocument();
    const nav = screen.getByRole("navigation", { name: "Main" });
    expect(within(nav).getAllByRole("link").map((link) => link.getAttribute("aria-label"))).toEqual([
      "Inbox",
      "Fresh Start",
      "Actions",
      "Runs",
      "Classification",
      "Settings",
    ]);
    expect(screen.getByRole("button", { name: "Sync" })).toBeInTheDocument();
    expect(screen.getByRole("button", { name: "Classify all" })).toBeInTheDocument();
  });

  it("has no accessibility violations", async () => {
    const { container } = renderAt("/");
    await screen.findByTestId("section-uncategorized");
    expect(await axe(container)).toHaveNoViolations();
  });

  it("says the mail is made up, once", async () => {
    renderAt("/");
    expect(await screen.findByText(/Sample mailbox:/)).toBeInTheDocument();
    expect(screen.queryByText(/Demo mode\./)).toBeNull();
  });

  it("shows banners when Gmail or Claude is not connected", async () => {
    mockDb.mode = { gmail: "real", runner: "routine" };
    mockDb.status = {
      ...mockDb.status,
      gmail: { state: "disconnected" },
      runner: { state: "not_connected", delivery: "callback" },
    };
    renderAt("/");
    expect(await screen.findByText(/Gmail is disconnected/)).toBeInTheDocument();
    expect(screen.getByText(/Claude isn.t connected/)).toBeInTheDocument();
    expect(screen.queryByText(/Demo mode\./)).toBeNull();
  });

  it("points to the question in Settings while the owner's key is for another address", async () => {
    mockDb.mode = { gmail: "real", runner: "routine" };
    mockDb.status = { ...mockDb.status, gmail: { state: "not_connected" } };
    server.use(
      http.get("/api/gmail/connection", () =>
        HttpResponse.json({ available: false, state: "not_connected", address: "owner@example.com", connected_at: null, owner: true, different_mailbox: true }),
      ),
    );
    renderAt("/");
    expect(await screen.findByText(/answer the question in Settings/)).toBeInTheDocument();
    expect(screen.getByRole("link", { name: "Answer in Settings" })).toHaveAttribute("href", "/settings");
    expect(screen.queryByText(/Gmail isn.t connected yet/)).toBeNull();
  });

  it("signs out to the login page", async () => {
    const user = userEvent.setup();
    const { router } = renderAt("/");
    await screen.findByTestId("section-uncategorized");
    await user.click(screen.getByRole("button", { name: "Sign out" }));
    await waitFor(() => expect(router.state.location.pathname).toBe("/login"));
  });
});

describe("signed out", () => {
  it("sends a visitor without a session to the login page", async () => {
    server.use(http.get("/api/session", unauthorized));
    const { router } = renderAt("/");
    expect(await screen.findByLabelText("Password")).toBeInTheDocument();
    expect(router.state.location.pathname).toBe("/login");
  });

  it("goes to login when any call answers 401", async () => {
    const user = userEvent.setup();
    const { router } = renderAt("/");
    const row = await screen.findByTestId(`row-uncategorized-${THREAD.invoice}`);
    // the session expires: the next call is refused and so is the session check
    server.use(http.get("/api/session", unauthorized), http.post("/api/threads/archive", unauthorized));
    await user.click(within(row).getByRole("button", { name: "Archive" }));
    await waitFor(() => expect(router.state.location.pathname).toBe("/login"));
  });

  it("signs in and goes to the inbox", async () => {
    const user = userEvent.setup();
    let signedIn = false;
    server.use(
      http.get("/api/session", ({ request }) =>
        signedIn
          ? HttpResponse.json({ csrf_token: "c", mode: mockDb.mode, app_version: "t", mailbox_id: null, user: { email: "owner@example.com", is_owner: true, features: ["inbox", "fresh_start"], must_change_password: false, mailbox: "sample", has_password: true } })
          : (void request, unauthorized()),
      ),
      http.post("/api/login", async ({ request }) => {
        const body = (await request.json()) as { password: string };
        if (body.password !== "right") return apiError(401, "invalid_credentials", "Wrong password.");
        signedIn = true;
        return new HttpResponse(null, { status: 204 });
      }),
    );
    const { router } = renderAt("/login");
    await user.type(await screen.findByLabelText("Email"), "owner@example.com");
    const field = await screen.findByLabelText("Password");
    expect(screen.getByRole("button", { name: "Sign in" })).toBeDisabled();

    await user.type(field, "wrong{Enter}");
    expect(await screen.findByRole("alert")).toHaveTextContent("That email or password isn't right.");
    expect(router.state.location.pathname).toBe("/login");

    await user.clear(field);
    await user.type(field, "right{Enter}");
    expect(await screen.findByTestId("section-uncategorized")).toBeInTheDocument();
    expect(router.state.location.pathname).toBe("/");
  });

  it("explains a rate limit", async () => {
    const user = userEvent.setup();
    server.use(
      http.get("/api/session", unauthorized),
      http.post("/api/login", () => apiError(429, "rate_limited", "Too many.", { "Retry-After": "600" })),
    );
    renderAt("/login");
    await user.type(await screen.findByLabelText("Email"), "owner@example.com");
    await user.type(await screen.findByLabelText("Password"), "x{Enter}");
    expect(await screen.findByRole("alert")).toHaveTextContent("about 10 minutes");
  });

  it("login page has no accessibility violations", async () => {
    server.use(http.get("/api/session", unauthorized));
    const { container } = renderAt("/login");
    await screen.findByLabelText("Password");
    expect(await axe(container)).toHaveNoViolations();
  });
});

describe("sync", () => {
  it("syncs on load and repeats on 202 until 200, with a new key each time", async () => {
    const keys: (string | null)[] = [];
    const bodies: unknown[] = [];
    let release: () => void = () => {};
    const gate = new Promise<void>((resolve) => (release = resolve));
    server.use(
      http.post("/api/sync", async ({ request }) => {
        keys.push(request.headers.get("idempotency-key"));
        bodies.push(await request.json());
        if (keys.length === 1) return HttpResponse.json({ progress: { done: 120, total: 300 } }, { status: 202 });
        if (keys.length === 2) {
          await gate;
          return HttpResponse.json({ progress: { done: 240, total: 300 } }, { status: 202 });
        }
        return HttpResponse.json({ ...(await (await fetch("/api/inbox")).json()), synced_at: "2026-12-16T13:00:00Z" });
      }),
    );
    renderAt("/");
    expect(await screen.findByText("Syncing 120 of 300")).toBeInTheDocument();
    expect(screen.getByRole("progressbar", { name: "Sync progress" })).toHaveAttribute("aria-valuenow", "40");
    release();
    await waitFor(() => expect(keys).toHaveLength(3));
    await waitFor(() => expect(screen.queryByRole("progressbar", { name: "Sync progress" })).toBeNull());
    expect(new Set(keys).size).toBe(3);
    expect(bodies).toEqual([{ full: false }, { full: false }, { full: false }]);
  });

  it("stays quiet when Gmail is not connected", async () => {
    mockDb.status = { ...mockDb.status, gmail: { state: "not_connected" } };
    server.use(http.post("/api/sync", () => apiError(502, "gmail_unavailable", "Gmail is not connected.")));
    renderAt("/");
    expect(await screen.findByText(/Gmail isn.t connected yet/)).toBeInTheDocument();
    expect(screen.queryByText("Sync failed")).toBeNull();
  });

  it("syncs again on focus, but at most every 30 seconds", async () => {
    let calls = 0;
    server.use(http.post("/api/sync", async () => ((calls += 1), HttpResponse.json(await (await fetch("/api/inbox")).json()))));
    vi.useFakeTimers({ toFake: ["Date"] });
    renderAt("/");
    await waitFor(() => expect(calls).toBe(1));
    window.dispatchEvent(new Event("focus"));
    expect(calls).toBe(1);
    vi.setSystemTime(Date.now() + 31_000);
    window.dispatchEvent(new Event("focus"));
    await waitFor(() => expect(calls).toBe(2));
  });

  it("the Sync button syncs now", async () => {
    const user = userEvent.setup();
    let calls = 0;
    server.use(http.post("/api/sync", async () => ((calls += 1), HttpResponse.json(await (await fetch("/api/inbox")).json()))));
    renderAt("/");
    await waitFor(() => expect(calls).toBe(1));
    await user.click(screen.getByRole("button", { name: "Sync" }));
    await waitFor(() => expect(calls).toBe(2));
  });
});

describe("classify all", () => {
  it("starts a run and says so", async () => {
    const user = userEvent.setup();
    renderAt("/");
    await screen.findByTestId("section-uncategorized");
    await user.click(screen.getByRole("button", { name: "Classify all" }));
    expect(await screen.findByText("Classify all started")).toBeInTheDocument();
    expect(mockDb.runs).toHaveLength(1);
  });

  it("is off, with a reason, when Claude is not connected", async () => {
    mockDb.status = { ...mockDb.status, runner: { state: "disabled", delivery: "callback" } };
    const user = userEvent.setup();
    renderAt("/");
    await screen.findByTestId("section-uncategorized");
    const button = screen.getByRole("button", { name: "Classify all" });
    await waitFor(() => expect(button).toHaveAttribute("aria-disabled", "true"));
    await user.click(button);
    expect(mockDb.runs).toHaveLength(0);
  });
});

describe("active runs", () => {
  const countRunPolls = () => {
    const state = { polls: 0 };
    server.use(
      http.get("/api/runs", ({ request }) => {
        state.polls += 1;
        const active = new URL(request.url).searchParams.get("active") === "true";
        return HttpResponse.json(active ? mockDb.runs.filter((run) => run.status === "running") : mockDb.runs);
      }),
    );
    return state;
  };

  it("does not poll when no run is active", async () => {
    const state = countRunPolls();
    renderAt("/");
    await screen.findByTestId("section-uncategorized");
    await new Promise((resolve) => setTimeout(resolve, 150));
    expect(state.polls).toBe(0);
  });

  it("polls while a run is active, then says it finished and reloads", async () => {
    mockDb.runs.push(makeRun());
    const state = countRunPolls();
    renderAt("/");
    const row = await screen.findByTestId(`row-uncategorized-${THREAD.invoice}`);
    expect(await within(row).findByRole("button", { name: /Working/ })).toBeInTheDocument();
    await waitFor(() => expect(state.polls).toBeGreaterThanOrEqual(1));

    mockDb.runs[0] = { ...mockDb.runs[0]!, status: "completed", outcome: { applied: 1, failed: 0, skipped: 0 } };
    expect(await screen.findByText("Classify finished", {}, { timeout: 6000 })).toBeInTheDocument();
    await waitFor(() => expect(within(screen.getByTestId(`row-uncategorized-${THREAD.invoice}`)).queryByRole("button", { name: /Working/ })).toBeNull());
    const polls = state.polls;
    await new Promise((resolve) => setTimeout(resolve, 400));
    expect(state.polls).toBe(polls);
  }, 12_000);

  it("does not poll while the tab is hidden", async () => {
    mockDb.runs.push(makeRun());
    const state = countRunPolls();
    vi.spyOn(document, "visibilityState", "get").mockReturnValue("hidden");
    renderAt("/");
    await screen.findByTestId(`row-uncategorized-${THREAD.invoice}`);
    await new Promise((resolve) => setTimeout(resolve, 150));
    expect(state.polls).toBe(0);
  });

  it("opens the run details from the working badge", async () => {
    const user = userEvent.setup();
    mockDb.runs.push(
      makeRun({ status: "needs_input", question: "Which posting?", postings: [{ number: 1, title: "Staff Engineer", company: "Foxglove", url: "https://example.com/jobs/1" }] }),
    );
    renderAt("/");
    const row = await screen.findByTestId(`row-uncategorized-${THREAD.invoice}`);
    await user.click(await within(row).findByRole("button", { name: /Working/ }));
    const dialog = await screen.findByRole("dialog", { name: "Classify" });
    expect(await within(dialog).findByText("Which posting?")).toBeInTheDocument();
    expect(within(dialog).getByText("Staff Engineer")).toBeInTheDocument();
    const link = within(dialog).getByRole("link", { name: /Open the Claude session/ });
    expect(link).toHaveAttribute("href", "https://claude.ai/code/session_example");
    expect(link).toHaveAttribute("rel", "noopener noreferrer");
  });
});
