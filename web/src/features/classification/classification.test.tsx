import { act, render, screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { http, HttpResponse } from "msw";
import { Link, Outlet, RouterProvider, createMemoryRouter } from "react-router-dom";
import { axe } from "vitest-axe";
import { beforeAll, beforeEach, describe, expect, it } from "vitest";
import { Providers } from "@/app/providers";
import { makeRun } from "@/mocks/fixtures";
import { mockDb } from "@/mocks/handlers";
import { server } from "@/mocks/server";
import { installDomPolyfills, renderWithApp } from "@/mocks/test-utils";
import { installPageMocks, type PageMocks } from "@/features/settings/mock-api";
import { ClassificationPage } from "./ClassificationPage";
import { draftFrom, problemsIn, toInput } from "./rules";

beforeAll(installDomPolyfills);

let mocks: PageMocks;
beforeEach(() => {
  mocks = installPageMocks();
});

const writes = (method: string, path: string) => mocks.calls.filter((call) => call.method === method && call.path === path);

function holdWrites() {
  let release!: () => void;
  mocks.gate = new Promise<void>((resolve) => (release = resolve));
  return () => {
    mocks.gate = null;
    release();
  };
}

async function ready() {
  await screen.findByRole("list", { name: "Categories" });
}

// A row's name is its label, then its summary.
const rowName = (name: string) => new RegExp(`^${name}(\\s|$)`);
const row = (name: string) => screen.getByRole("button", { name: rowName(name) });

/** Opens a category's row (if it is closed) and returns its fields. */
async function openCategory(user: ReturnType<typeof userEvent.setup>, name: string) {
  if (row(name).getAttribute("aria-expanded") !== "true") await user.click(row(name));
  return screen.getByRole("group", { name });
}

describe("rules.ts", () => {
  it("round-trips categories and leaves empty ones out", () => {
    const draft = draftFrom(mocks.classification);
    const input = toInput(draft, ["news", "job-hunt"]);
    expect(input.categories).toEqual(mocks.classification.categories);
    expect(toInput({ ...draft, categories: { ...draft.categories, "job-hunt": { description: " ", keywords: " , ", examples: "\n" } } }, ["news", "job-hunt"]).categories).toHaveLength(1);
  });
  it("splits keywords on commas and examples on lines, and reports limits", () => {
    const input = toInput({ ...draftFrom(mocks.classification), categories: { news: { description: "d", keywords: "a, b,\nc", examples: "x\n\ny" } } }, ["news"]);
    expect(input.categories[0]).toMatchObject({ keywords: ["a", "b", "c"], examples: ["x", "y"] });
    expect(problemsIn({ ...input, general: "x".repeat(8001) })).toEqual(["General instructions are over 8000 characters."]);
    expect(problemsIn({ ...input, categories: [{ label: "n", description: "", keywords: Array(51).fill("k"), examples: ["e".repeat(501)] }] })).toHaveLength(2);
  });
});

describe("the form", () => {
  it("shows the general instructions, one category per base label, and both switches", async () => {
    renderWithApp(<ClassificationPage />);
    await ready();
    expect(screen.getByRole("textbox", { name: "General instructions" })).toHaveValue("Be strict.");
    const user = userEvent.setup();
    const categories = screen.getByRole("list", { name: "Categories" });
    expect(within(categories).getAllByRole("button").map((button) => button.getAttribute("aria-expanded"))).toEqual(["false", "false"]);
    expect(within(categories).queryByRole("group")).toBeNull();
    const news = await openCategory(user, "news");
    expect(within(news).getByLabelText("Description")).toHaveValue("Newsletters and digests");
    expect(within(news).getByLabelText("Keywords (separate with commas)")).toHaveValue("digest, weekly");
    expect(within(news).getByLabelText("Examples (one per line)")).toHaveValue("Weekly digest: tooling");
    expect((await openCategory(user, "job-hunt")).querySelector("textarea")).toHaveValue("");
    expect(screen.getByRole("switch", { name: "Archive when the latest message is only ‘done’." })).toBeChecked();
    expect(screen.getByRole("switch", { name: "Allow the classifier to suggest a label that does not exist yet." })).not.toBeChecked();
  });

  it("opens one category at a time, closes it on a second press, and keeps what was typed", async () => {
    const user = userEvent.setup();
    renderWithApp(<ClassificationPage />);
    await ready();
    row("news").focus();
    await user.keyboard("{Enter}");
    expect(row("news")).toHaveAttribute("aria-expanded", "true");
    const description = within(screen.getByRole("group", { name: "news" })).getByLabelText("Description");
    await user.type(description, " and more");
    await user.click(row("job-hunt"));
    expect(row("news")).toHaveAttribute("aria-expanded", "false");
    expect(screen.queryByRole("group", { name: "news" })).toBeNull();
    expect(row("news")).toHaveTextContent("Newsletters and digests and more · 2 keywords · 1 example");
    await user.click(row("job-hunt"));
    expect(row("job-hunt")).toHaveAttribute("aria-expanded", "false");
    expect(within(await openCategory(user, "news")).getByLabelText("Description")).toHaveValue("Newsletters and digests and more");
  });

  it("shows the server's preview, read only, and says it is the saved rules", async () => {
    renderWithApp(<ClassificationPage />);
    await ready();
    const heading = screen.getByRole("heading", { name: "Preview" });
    const card = heading.closest("section") as HTMLElement;
    expect(card.querySelector("pre")).toHaveTextContent("Rules v3");
    expect(card.querySelector("pre")).toHaveTextContent("news: Newsletters and digests");
    expect(within(card).queryByRole("textbox")).toBeNull();
  });

  it("says plainly when saved rules apply and what changes the account skill", async () => {
    renderWithApp(<ClassificationPage />);
    await ready();
    expect(screen.getAllByText(/Saved rules apply from the next classify run/)).toHaveLength(2);
    expect(screen.getByText(/changes only when you accept the emailed text on a card/)).toBeInTheDocument();
  });

  it("saves edits, sends the whole rules, and shows the new version only after the server confirms", async () => {
    const user = userEvent.setup();
    const release = holdWrites();
    renderWithApp(<ClassificationPage />);
    await ready();
    expect(screen.getByRole("button", { name: "Save rules" })).toBeDisabled();
    await user.type(screen.getByRole("textbox", { name: "General instructions" }), " Archive receipts.");
    const job = await openCategory(user, "job-hunt");
    await user.type(within(job).getByLabelText("Description"), "Recruiters and postings");
    await user.type(within(job).getByLabelText("Keywords (separate with commas)"), "role, offer");
    await user.type(within(job).getByLabelText("Examples (one per line)"), "Senior engineer{Enter}Staff role");
    await user.click(screen.getByRole("switch", { name: /suggest a label/ }));
    expect(screen.getByText("You have unsaved changes.")).toBeInTheDocument();

    await user.click(screen.getByRole("button", { name: "Save rules" }));
    await waitFor(() => expect(writes("PUT", "/api/classification")).toHaveLength(1));
    expect(screen.queryByText(/Rules saved as version/)).toBeNull();
    expect(screen.getByText("You have unsaved changes.")).toBeInTheDocument();
    await act(async () => release());

    expect(await screen.findByText("Rules saved as version 4")).toBeInTheDocument();
    expect(writes("PUT", "/api/classification")[0]?.body).toEqual({
      general: "Be strict. Archive receipts.",
      categories: [
        { label: "news", description: "Newsletters and digests", keywords: ["digest", "weekly"], examples: ["Weekly digest: tooling"] },
        { label: "job-hunt", description: "Recruiters and postings", keywords: ["role", "offer"], examples: ["Senior engineer", "Staff role"] },
      ],
      archive_done: true,
      allow_new_labels: true,
    });
    await waitFor(() => expect(screen.getByText("Saved. Version 4.")).toBeInTheDocument());
    expect(screen.getByText(/Rules v4/)).toBeInTheDocument();
    expect(screen.getByText("Rules version 4.")).toBeInTheDocument();
    expect(screen.getByText("Out of date")).toBeInTheDocument();
  });

  it("keeps the edits and shows the error when saving fails", async () => {
    const user = userEvent.setup();
    mocks.fail.set("PUT /api/classification", { status: 422, code: "validation_error", message: "Rules too long." });
    renderWithApp(<ClassificationPage />);
    await ready();
    await user.type(screen.getByRole("textbox", { name: "General instructions" }), " More.");
    await user.click(screen.getByRole("button", { name: "Save rules" }));
    expect(await screen.findByText("Rules too long.")).toBeInTheDocument();
    expect(screen.getByRole("textbox", { name: "General instructions" })).toHaveValue("Be strict. More.");
    expect(screen.getByText("You have unsaved changes.")).toBeInTheDocument();
    expect(screen.queryByText(/Rules saved as version/)).toBeNull();
  });

  it("refuses rules over the limits before asking the server", async () => {
    const user = userEvent.setup();
    renderWithApp(<ClassificationPage />);
    await ready();
    const news = await openCategory(user, "news");
    const keywords = within(news).getByLabelText("Keywords (separate with commas)");
    await user.clear(keywords);
    await user.click(keywords);
    await user.paste(Array.from({ length: 51 }, (_, i) => `k${i}`).join(","));
    await user.click(screen.getByRole("button", { name: "Save rules" }));
    expect(await screen.findByRole("alert")).toHaveTextContent("news: use 50 keywords or fewer.");
    expect(writes("PUT", "/api/classification")).toHaveLength(0);
  });

  it("discards changes", async () => {
    const user = userEvent.setup();
    renderWithApp(<ClassificationPage />);
    await ready();
    await user.type(screen.getByRole("textbox", { name: "General instructions" }), "xyz");
    await user.click(screen.getByRole("button", { name: "Discard changes" }));
    expect(screen.getByRole("textbox", { name: "General instructions" })).toHaveValue("Be strict.");
    expect(screen.getByRole("button", { name: "Save rules" })).toBeDisabled();
  });

  it("keeps saved categories whose label is gone, and says when labels can't load", async () => {
    mocks.classification.categories.push({ label: "old-label", description: "Was a label", keywords: [], examples: [] });
    server.use(http.get("/api/labels", () => HttpResponse.json({ error: { code: "internal_error", message: "x" } }, { status: 500 })));
    renderWithApp(<ClassificationPage />);
    await ready();
    expect(screen.getByText(/Couldn’t load your labels, so only categories you already saved are shown/)).toBeInTheDocument();
    expect(within(screen.getByRole("list", { name: "Categories" })).getByRole("button", { name: rowName("old-label") })).toBeInTheDocument();
  });
});

describe("unsaved changes guard", () => {
  function renderInRouter() {
    const router = createMemoryRouter(
      [
        {
          element: (
            <>
              <Link to="/other">Go elsewhere</Link>
              <Outlet />
            </>
          ),
          children: [
            { path: "/", element: <ClassificationPage /> },
            { path: "/other", element: <p>Other page</p> },
          ],
        },
      ],
      { initialEntries: ["/"] },
    );
    return render(
      <Providers>
        <RouterProvider router={router} />
      </Providers>,
    );
  }

  it("lets you leave freely when nothing changed", async () => {
    const user = userEvent.setup();
    renderInRouter();
    await ready();
    await user.click(screen.getByRole("link", { name: "Go elsewhere" }));
    expect(await screen.findByText("Other page")).toBeInTheDocument();
  });

  it("asks before leaving with changes; Cancel stays, Leave goes", async () => {
    const user = userEvent.setup();
    renderInRouter();
    await ready();
    await user.type(screen.getByRole("textbox", { name: "General instructions" }), "!");
    await user.click(screen.getByRole("link", { name: "Go elsewhere" }));
    const dialog = await screen.findByRole("alertdialog", { name: "Leave without saving?" });
    await user.click(within(dialog).getByRole("button", { name: "Cancel" }));
    expect(screen.queryByText("Other page")).toBeNull();
    expect(screen.getByRole("textbox", { name: "General instructions" })).toHaveValue("Be strict.!");

    await user.click(screen.getByRole("link", { name: "Go elsewhere" }));
    await user.click(within(await screen.findByRole("alertdialog")).getByRole("button", { name: "Leave without saving" }));
    expect(await screen.findByText("Other page")).toBeInTheDocument();
  });

  it("asks the browser to warn on reload only while there are changes", async () => {
    const user = userEvent.setup();
    renderWithApp(<ClassificationPage />);
    await ready();
    const clean = new Event("beforeunload", { cancelable: true });
    window.dispatchEvent(clean);
    expect(clean.defaultPrevented).toBe(false);
    await user.type(screen.getByRole("textbox", { name: "General instructions" }), "!");
    const dirty = new Event("beforeunload", { cancelable: true });
    window.dispatchEvent(dirty);
    expect(dirty.defaultPrevented).toBe(true);
  });
});

describe("account skill", () => {
  it("shows the version, the synced version and that they match", async () => {
    renderWithApp(<ClassificationPage />);
    await ready();
    expect(screen.getByText("Rules version 3.")).toBeInTheDocument();
    expect(screen.getByText("The account skill matches version 3.")).toBeInTheDocument();
    expect(screen.getByText("In sync")).toBeInTheDocument();
    expect(screen.getByRole("button", { name: "Mark as synced" })).toHaveAttribute("aria-disabled", "true");
    expect(screen.getByRole("button", { name: "Mark as synced" })).toHaveAccessibleDescription(/already marked/);
  });

  it("starts Send to Claude, follows the run, and says what to look for", async () => {
    const user = userEvent.setup();
    mocks.classification = { ...mocks.classification, skill_synced_version: 2 };
    mocks.nextRun = makeRun({ id: "run_send", action_id: null, kind: "propose_skill_update", skill: null, thread_ids: [], status: "running" });
    renderWithApp(<ClassificationPage />);
    await ready();
    expect(screen.getByText("Out of date")).toBeInTheDocument();
    await user.click(screen.getByRole("button", { name: "Send to Claude" }));
    await waitFor(() => expect(writes("POST", "/api/classification/send-to-claude")).toHaveLength(1));
    expect(await screen.findByText(/Sending the rules to Claude: Working/)).toBeInTheDocument();
    expect(screen.getByText(/look for the email from Claude/)).toBeInTheDocument();
  });

  it("explains why Send to Claude is off with unsaved changes, and when Claude isn't connected", async () => {
    const user = userEvent.setup();
    renderWithApp(<ClassificationPage />);
    await ready();
    await user.type(screen.getByRole("textbox", { name: "General instructions" }), "!");
    const send = screen.getByRole("button", { name: "Send to Claude" });
    expect(send).toHaveAttribute("aria-disabled", "true");
    expect(send).toHaveAccessibleDescription(/Save your changes first/);
    await user.click(send);
    expect(writes("POST", "/api/classification/send-to-claude")).toHaveLength(0);
  });

  it("is off with a reason when Claude isn't connected", async () => {
    mockDb.status = { ...mockDb.status, runner: { state: "disabled", delivery: "callback" } };
    const user = userEvent.setup();
    renderWithApp(<ClassificationPage />);
    await ready();
    const send = screen.getByRole("button", { name: "Send to Claude" });
    await waitFor(() => expect(send).toHaveAccessibleDescription(/Claude isn't connected/));
    await user.click(send);
    expect(writes("POST", "/api/classification/send-to-claude")).toHaveLength(0);
  });

  it("marks as synced only after a confirmation and the server's answer", async () => {
    const user = userEvent.setup();
    mocks.classification = { ...mocks.classification, skill_synced_version: 1 };
    renderWithApp(<ClassificationPage />);
    await ready();
    await user.click(screen.getByRole("button", { name: "Mark as synced" }));
    const dialog = await screen.findByRole("alertdialog");
    await user.click(within(dialog).getByRole("button", { name: "Cancel" }));
    expect(writes("POST", "/api/classification/mark-synced")).toHaveLength(0);
    await user.click(screen.getByRole("button", { name: "Mark as synced" }));
    await user.click(within(await screen.findByRole("alertdialog")).getByRole("button", { name: "Mark as synced" }));
    expect(await screen.findByText("Marked as synced")).toBeInTheDocument();
    expect(await screen.findByText("In sync")).toBeInTheDocument();
  });

  it("shows an error and stays out of date when marking fails", async () => {
    const user = userEvent.setup();
    mocks.classification = { ...mocks.classification, skill_synced_version: 1 };
    mocks.fail.set("POST /api/classification/mark-synced", { status: 500, code: "internal_error", message: "Nope." });
    renderWithApp(<ClassificationPage />);
    await ready();
    await user.click(screen.getByRole("button", { name: "Mark as synced" }));
    await user.click(within(await screen.findByRole("alertdialog")).getByRole("button", { name: "Mark as synced" }));
    expect(await screen.findByText("Nope.")).toBeInTheDocument();
    expect(screen.getByText("Out of date")).toBeInTheDocument();
    expect(screen.queryByText("Marked as synced")).toBeNull();
  });
});

describe("states", () => {
  it("shows loading, then an error with Try again that recovers", async () => {
    const user = userEvent.setup();
    let failing = true;
    server.use(http.get("/api/classification", () => (failing ? HttpResponse.json({ error: { code: "internal_error", message: "x" } }, { status: 500 }) : HttpResponse.json(mocks.classification))));
    renderWithApp(<ClassificationPage />);
    expect(screen.getByRole("status", { name: "Loading" })).toBeInTheDocument();
    expect(await screen.findByText("Couldn’t load the rules.")).toBeInTheDocument();
    failing = false;
    await user.click(screen.getByRole("button", { name: "Try again" }));
    await ready();
  });

  it("says so when there are no labels", async () => {
    mockDb.labels = [];
    mocks.classification = { ...mocks.classification, categories: [] };
    renderWithApp(<ClassificationPage />);
    expect(await screen.findByText(/You have no labels yet/)).toBeInTheDocument();
  });

  it("has no accessibility violations", async () => {
    const { container } = renderWithApp(<ClassificationPage />);
    await ready();
    expect(await axe(container)).toHaveNoViolations();
  });
});

describe("help for labels with no description", () => {
  it("explains what to do, lists the labels with no description and jumps to each one's box", async () => {
    const user = userEvent.setup();
    renderWithApp(<ClassificationPage />);
    await ready();
    const help = screen.getByRole("region", { name: "Labels without a description" });
    expect(help).toHaveTextContent("Claude can only choose from your own labels");
    expect(within(help).getByText("job-hunt")).toBeInTheDocument();
    expect(within(help).queryByText("news")).toBeNull(); // news already has a description
    await user.click(within(help).getByRole("button", { name: "Add details for job-hunt" }));
    const group = screen.getByRole("group", { name: "job-hunt" });
    expect(within(group).getByLabelText("Description")).toHaveFocus();
  });

  it("creates a label without leaving the page, and refuses a bad name before asking the server", async () => {
    const user = userEvent.setup();
    renderWithApp(<ClassificationPage />);
    await ready();
    const before = mockDb.labels.length;
    await user.click(screen.getByRole("button", { name: "Create label" }));
    expect(await screen.findByRole("alert")).toBeInTheDocument();
    expect(mockDb.labels).toHaveLength(before);
    await user.type(screen.getByRole("textbox", { name: "New label name" }), "taxes");
    await user.click(screen.getByRole("button", { name: "Create label" }));
    await waitFor(() => expect(mockDb.labels.map((label) => label.name)).toContain("taxes"));
  });

  it("with no labels at all, says to create one", async () => {
    mockDb.labels = [];
    mocks.classification = { ...mocks.classification, categories: [] };
    renderWithApp(<ClassificationPage />);
    expect(await screen.findByText(/You have no labels yet/)).toBeInTheDocument();
    expect(screen.getByRole("textbox", { name: "New label name" })).toBeInTheDocument();
    expect(screen.queryByRole("list", { name: "Categories" })).toBeNull();
  });
});
