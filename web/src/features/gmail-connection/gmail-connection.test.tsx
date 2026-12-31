import { screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { http, HttpResponse } from "msw";
import { StrictMode } from "react";
import { beforeAll, describe, expect, it, vi } from "vitest";
import { axe } from "vitest-axe";
import { apiError } from "@/mocks/handlers";
import { server } from "@/mocks/server";
import { installDomPolyfills, renderWithApp } from "@/mocks/test-utils";
import { browser } from "./browser";
import { GmailCallbackPage } from "./GmailCallbackPage";
import { GmailConnectionCard } from "./GmailConnectionCard";

beforeAll(installDomPolyfills);

const CONNECTED = { available: true, state: "connected", address: "robin.tester@example.com", connected_at: "2026-12-01T10:00:00Z" };

const callback = (query: string) =>
  renderWithApp(
    <StrictMode>
      <GmailCallbackPage />
    </StrictMode>,
    { route: `/gmail/callback?${query}` },
  );

describe("connect your own Gmail", () => {
  it("hands Google's answer to the server once, then loads the app afresh", async () => {
    const bodies: unknown[] = [];
    server.use(
      http.post("/api/gmail/connection/finish", async ({ request }) => {
        bodies.push(await request.json());
        return HttpResponse.json(CONNECTED);
      }),
    );
    const replace = vi.spyOn(browser, "replace").mockImplementation(() => undefined);
    callback("code=one-time&state=s1");

    await waitFor(() => expect(replace).toHaveBeenCalledWith("/"));
    expect(bodies).toEqual([{ state: "s1", code: "one-time", error: null }]);
  });

  it("says plainly why it failed, and starts over", async () => {
    server.use(
      http.post("/api/gmail/connection/finish", () => apiError(409, "gmail_in_use", "In use.")),
      http.post("/api/gmail/connection/start", () => HttpResponse.json({ url: "https://example.com/consent" })),
    );
    const assign = vi.spyOn(browser, "assign").mockImplementation(() => undefined);
    callback("code=one-time&state=s1");

    expect(await screen.findByRole("alert")).toHaveTextContent("already connected to another Winnowbox account");
    await userEvent.click(screen.getByRole("button", { name: "Try again" }));
    await waitFor(() => expect(assign).toHaveBeenCalledWith("https://example.com/consent"));
  });

  it("disconnects only after a confirmation, and says when Google couldn't be told", async () => {
    let deletes = 0;
    server.use(
      http.get("/api/gmail/connection", () => HttpResponse.json(CONNECTED)),
      http.delete("/api/gmail/connection", () => {
        deletes += 1;
        return HttpResponse.json({ revoked: false });
      }),
    );
    const replace = vi.spyOn(browser, "replace").mockImplementation(() => undefined);
    const { container } = renderWithApp(<GmailConnectionCard />);

    await userEvent.click(await screen.findByRole("button", { name: "Disconnect" }));
    expect(deletes).toBe(0);
    expect((await axe(container)).violations).toEqual([]);
    await userEvent.click(within(screen.getByRole("alertdialog")).getByRole("button", { name: "Disconnect" }));

    const link = await screen.findByRole("link", { name: /permissions/ });
    expect(link).toHaveAttribute("href", "https://myaccount.google.com/permissions");
    expect(replace).not.toHaveBeenCalled();
    await userEvent.click(screen.getByRole("button", { name: "Continue" }));
    expect(replace).toHaveBeenCalledWith("/settings");
  });

  it("lets the owner disconnect the deployment's mailbox, and says what that deletes", async () => {
    let deletes = 0;
    server.use(
      http.get("/api/gmail/connection", () => HttpResponse.json({ ...CONNECTED, available: false, connected_at: null, owner: true })),
      http.delete("/api/gmail/connection", () => {
        deletes += 1;
        return HttpResponse.json({ revoked: true });
      }),
    );
    const replace = vi.spyOn(browser, "replace").mockImplementation(() => undefined);
    renderWithApp(<GmailConnectionCard />);

    await userEvent.click(await screen.findByRole("button", { name: "Disconnect" }));
    const dialog = screen.getByRole("alertdialog");
    expect(dialog).toHaveTextContent("Fresh Start runs");
    expect(deletes).toBe(0);
    await userEvent.click(within(dialog).getByRole("button", { name: "Disconnect" }));
    await waitFor(() => expect(replace).toHaveBeenCalledWith("/settings"));
  });

  it("asks what to do when the owner's key is for another address, and deletes only after a confirmation", async () => {
    const answers: unknown[] = [];
    server.use(
      http.get("/api/gmail/connection", () =>
        HttpResponse.json({ ...CONNECTED, available: false, connected_at: null, owner: true, state: "not_connected", different_mailbox: true }),
      ),
      http.post("/api/gmail/connection/different-mailbox", async ({ request }) => {
        answers.push(await request.json());
        return HttpResponse.json(CONNECTED);
      }),
    );
    const replace = vi.spyOn(browser, "replace").mockImplementation(() => undefined);
    renderWithApp(<GmailConnectionCard />);

    await userEvent.click(await screen.findByRole("button", { name: "Different mailbox: delete" }));
    expect(answers).toEqual([]);
    await userEvent.click(within(screen.getByRole("alertdialog")).getByRole("button", { name: "Delete" }));
    await waitFor(() => expect(replace).toHaveBeenCalledWith("/settings"));
    expect(answers).toEqual([{ delete_saved: true }]);
  });

  it("says so when the question was answered already, and shows what is true now", async () => {
    let asked = true;
    server.use(
      http.get("/api/gmail/connection", () =>
        HttpResponse.json({ ...CONNECTED, available: false, connected_at: null, owner: true, state: asked ? "not_connected" : "connected", different_mailbox: asked }),
      ),
      http.post("/api/gmail/connection/different-mailbox", () => {
        asked = false;
        return apiError(409, "already_answered", "This was already answered, perhaps in another tab. Nothing was changed.");
      }),
    );
    renderWithApp(<GmailConnectionCard />);

    await userEvent.click(await screen.findByRole("button", { name: "Same mailbox, new address: keep" }));
    expect(await screen.findByRole("button", { name: "Disconnect" })).toBeInTheDocument();
    expect(screen.getAllByText(/already answered/).length).toBeGreaterThan(0);
  });
});
