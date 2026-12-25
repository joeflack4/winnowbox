import { useQueryClient } from "@tanstack/react-query";
import { act, screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { http, HttpResponse } from "msw";
import { useState } from "react";
import { axe } from "vitest-axe";
import { beforeAll, beforeEach, describe, expect, it, vi } from "vitest";
import { setNetworkRetryDelays } from "@/api/client";
import { queryKeys } from "@/api/keys";
import type { ThreadMessage, ThreadSummary } from "@/api/models";
import { THREAD } from "@/mocks/fixtures";
import { apiError, mockDb } from "@/mocks/handlers";
import { server } from "@/mocks/server";
import { installDomPolyfills, renderWithApp } from "@/mocks/test-utils";
import type { ThreadFocus } from "@/features/inbox/slots";
import { resetDrafts } from "./drafts";
import { ThreadPanel } from "./ThreadPanel";

beforeAll(installDomPolyfills);
beforeEach(() => {
  resetDrafts();
  setNetworkRetryDelays([0, 0]);
});

const ID = THREAD.invoice;
const DEFAULT_TO = "billing.team@example.com";

function message(n: number, over: Partial<ThreadMessage> = {}): ThreadMessage {
  return {
    id: `m${n}`,
    from: `Person ${n} <p${n}@example.com>`,
    to: ["owner@example.com"],
    cc: [],
    date: new Date(Date.UTC(2026, 11, 1, 12, n)).toISOString(),
    from_owner: false,
    text: `Body of message ${n}`,
    quoted_text: "",
    attachments: [],
    ...over,
  };
}

function setMessages(messages: ThreadMessage[], id: string = ID) {
  const entry = mockDb.threads.get(id);
  if (entry) entry.detail.messages = messages;
}

interface HarnessProps {
  initialFocus?: ThreadFocus | null;
  onClose?: () => void;
}

/** Stands in for the inbox row: owns the open state, the focus request and a "background refresh". */
function Harness({ initialFocus = null, onClose }: HarnessProps) {
  const client = useQueryClient();
  const [open, setOpen] = useState(true);
  const [focus, setFocus] = useState<ThreadFocus | null>(initialFocus);
  const [thread, setThread] = useState<ThreadSummary>(() => mockDb.threads.get(ID)!.summary);
  const ask = (target: ThreadFocus["target"]) => setFocus((previous) => ({ target, nonce: (previous?.nonce ?? 0) + 1 }));
  return (
    <div>
      <button onClick={() => ask("reply")}>ask reply</button>
      <button onClick={() => ask("forward")}>ask forward</button>
      <button onClick={() => setOpen((value) => !value)}>toggle thread</button>
      <button
        onClick={() => {
          setThread((previous) => ({ ...previous, chips: [...previous.chips, "refreshed"] }));
          void client.invalidateQueries({ queryKey: queryKeys.inbox });
          void client.invalidateQueries({ queryKey: queryKeys.thread(ID) });
        }}
      >
        refresh
      </button>
      {open ? (
        <ThreadPanel
          thread={thread}
          sectionKey="uncategorized"
          focus={focus}
          onClose={() => {
            setOpen(false);
            onClose?.();
          }}
        />
      ) : null}
    </div>
  );
}

async function openPanel(props: HarnessProps = {}) {
  const view = renderWithApp(<Harness {...props} />);
  await screen.findByLabelText("To");
  return view;
}

const toField = () => screen.getByLabelText("To");
const ccField = () => screen.getByLabelText("Cc");
const textBox = () => screen.getByLabelText("Message") as HTMLTextAreaElement;
const sendButton = () => screen.getByRole("button", { name: /^Send/ });
const chips = (label: string) => screen.queryAllByRole("button", { name: new RegExp(`^Remove .* from ${label}$`) }).map((b) => b.getAttribute("aria-label"));

interface SentRequest {
  key: string | null;
  body: Record<string, unknown>;
}

/** Replace the reply (or forward) route: record each request, and optionally add the sent message to the thread. */
function captureSends(kind: "reply" | "forward", respond?: (request: SentRequest) => Response | Promise<Response>) {
  const sent: SentRequest[] = [];
  server.use(
    http.post(`/api/threads/:id/${kind}`, async ({ request }) => {
      const captured = { key: request.headers.get("Idempotency-Key"), body: (await request.json()) as Record<string, unknown> };
      sent.push(captured);
      if (respond) return respond(captured);
      mockDb.threads.get(ID)?.detail.messages.push(
        message(99, {
          id: "sent-1",
          from: "Owner <owner@example.com>",
          from_owner: true,
          date: "2026-12-20T10:00:00Z",
          text: String(captured.body.text),
        }),
      );
      return HttpResponse.json({ status: "sent", message_id: "sent-1", thread: mockDb.threads.get(ID)?.summary ?? null });
    }),
  );
  return sent;
}

describe("messages", () => {
  it("shows one card per message, oldest first, with sender, date and text with line breaks", async () => {
    setMessages([message(3), message(1, { text: "First line\nSecond line" }), message(2)]);
    await openPanel();
    const cards = screen.getAllByRole("article");
    expect(cards.map((card) => card.getAttribute("aria-label"))).toEqual(["Message from Person 1 <p1@example.com>", "Message from Person 2 <p2@example.com>", "Message from Person 3 <p3@example.com>"]);
    const first = within(cards[0]!);
    expect(first.getByText("Person 1 <p1@example.com>")).toBeInTheDocument();
    expect(first.getByText(/First line/).textContent).toBe("First line\nSecond line");
    expect(first.getByText(/First line/).className).toContain("whitespace-pre-wrap");
    expect(cards[0]!.querySelector("time")).toHaveAttribute("datetime", "2026-12-01T12:01:00.000Z");
  });

  it("folds quoted history behind 'Show quoted text'", async () => {
    const user = userEvent.setup();
    setMessages([message(1, { quoted_text: "> an earlier message" })]);
    await openPanel();
    const toggle = screen.getByRole("button", { name: "Show quoted text" });
    expect(toggle).toHaveAttribute("aria-expanded", "false");
    expect(screen.queryByText(/an earlier message/)).toBeNull();
    await user.click(toggle);
    expect(screen.getByText(/an earlier message/)).toBeInTheDocument();
    expect(screen.getByRole("button", { name: "Hide quoted text" })).toHaveAttribute("aria-expanded", "true");
  });

  it("makes only http and https links clickable, shows the address, and never renders HTML", async () => {
    const html = '<img src=x onerror="window.hacked=1"><script>window.hacked=1</script>';
    setMessages([message(1, { text: `Read https://example.com/page?a=1 or mailto:me@example.com or javascript:alert(1)\n${html}` })]);
    const { container } = await openPanel();
    const links = within(screen.getByRole("article")).getAllByRole("link");
    expect(links).toHaveLength(1);
    expect(links[0]).toHaveTextContent("https://example.com/page?a=1");
    expect(links[0]).toHaveAttribute("href", "https://example.com/page?a=1");
    expect(links[0]).toHaveAttribute("rel", "noopener noreferrer");
    expect(container.querySelector("article img, article script")).toBeNull();
    expect(screen.getByRole("article")).toHaveTextContent(html);
  });

  it("keeps a 30 message thread usable: older ones are one line each and open on click", async () => {
    const user = userEvent.setup();
    setMessages(Array.from({ length: 30 }, (_, index) => message(index + 1)));
    await openPanel();
    expect(screen.getAllByRole("article")).toHaveLength(2);
    expect(screen.getByText("Body of message 30")).toBeInTheDocument();
    const collapsed = screen.getAllByRole("button", { name: /^Show message from/ });
    expect(collapsed).toHaveLength(28);
    expect(collapsed[0]).toHaveAttribute("aria-expanded", "false");
    expect(collapsed[0]).toHaveTextContent("Body of message 1");

    await user.click(collapsed[5]!);
    expect(screen.getAllByRole("article")).toHaveLength(3);
    expect(screen.getByText("Body of message 6")).toBeInTheDocument();
    await user.click(screen.getByRole("button", { name: "Collapse message from Person 6 <p6@example.com>" }));
    expect(screen.getAllByRole("article")).toHaveLength(2);

    await user.click(screen.getByRole("button", { name: "Open all 28 older messages" }));
    expect(screen.getAllByRole("article")).toHaveLength(30);
    await user.click(screen.getByRole("button", { name: "Collapse older messages" }));
    expect(screen.getAllByRole("article")).toHaveLength(2);
  });

  it("closes from its button and on Escape", async () => {
    const user = userEvent.setup();
    const onClose = vi.fn();
    await openPanel({ onClose });
    await user.click(screen.getByRole("button", { name: "Close thread" }));
    expect(onClose).toHaveBeenCalledTimes(1);
    await user.click(screen.getByRole("button", { name: "toggle thread" }));
    await screen.findByLabelText("To");
    await user.type(textBox(), "{Escape}");
    expect(onClose).toHaveBeenCalledTimes(2);
  });

  it("shows a message when the thread cannot be loaded, with a retry", async () => {
    server.use(http.get("/api/threads/:id", () => apiError(502, "gmail_unavailable", "Gmail is down.")));
    renderWithApp(<Harness />);
    expect(await screen.findByText(/Couldn.t load this thread/)).toHaveTextContent("Gmail is down.");
    expect(screen.getByRole("button", { name: "Try again" })).toBeInTheDocument();
  });
});

describe("recipients", () => {
  it("starts with the reply defaults as chips", async () => {
    await openPanel();
    expect(chips("To")).toEqual([`Remove ${DEFAULT_TO} from To`]);
    expect(screen.getByText(/Subject: Re: Invoice 2041/)).toBeInTheDocument();
  });

  it("adds with Enter, comma and Tab, removes with Backspace and the remove button", async () => {
    const user = userEvent.setup();
    await openPanel();
    await user.type(toField(), "a@example.com{Enter}");
    await user.type(toField(), "b@example.com,");
    await user.type(toField(), "c@example.com{Tab}");
    expect(chips("To")).toEqual([DEFAULT_TO, "a@example.com", "b@example.com", "c@example.com"].map((a) => `Remove ${a} from To`));

    await user.click(toField());
    await user.keyboard("{Backspace}");
    expect(chips("To")).toHaveLength(3);
    await user.click(screen.getByRole("button", { name: "Remove a@example.com from To" }));
    expect(chips("To")).toEqual([DEFAULT_TO, "b@example.com"].map((a) => `Remove ${a} from To`));
  });

  it("lets a chip be removed from the keyboard", async () => {
    const user = userEvent.setup();
    await openPanel();
    toField().focus();
    await user.tab({ shift: true });
    expect(screen.getByRole("button", { name: `Remove ${DEFAULT_TO} from To` })).toHaveFocus();
    await user.keyboard("{Enter}");
    expect(screen.queryByRole("button", { name: /Remove .* from To/ })).toBeNull();
    expect(toField()).toHaveFocus();
  });

  it("adds several pasted addresses at once and reports the bad ones", async () => {
    const user = userEvent.setup();
    await openPanel();
    await user.click(ccField());
    await user.paste("Maya Chen <maya@example.com>, sam@example.com; nope\nlee@example.com");
    expect(chips("Cc")).toEqual(["maya@example.com", "sam@example.com", "lee@example.com"].map((a) => `Remove ${a} from Cc`));
    expect(screen.getByText(/“nope” isn't a valid email address/)).toBeInTheDocument();
    expect(ccField()).toHaveValue("nope");
    expect(ccField()).toHaveAttribute("aria-invalid", "true");
  });

  it("refuses an invalid address with a message and keeps what was typed", async () => {
    const user = userEvent.setup();
    await openPanel();
    await user.type(toField(), "not-an-address{Enter}");
    expect(screen.getByRole("alert")).toHaveTextContent("“not-an-address” isn't a valid email address.");
    expect(toField()).toHaveValue("not-an-address");
    expect(chips("To")).toHaveLength(1);
  });

  it("says so when an address is already there, and stops at 20", async () => {
    const user = userEvent.setup();
    await openPanel();
    await user.type(toField(), `${DEFAULT_TO.toUpperCase()}{Enter}`);
    expect(screen.getByText("Already added.")).toBeInTheDocument();
    await user.paste(Array.from({ length: 25 }, (_, index) => `p${index}@example.com`).join(","));
    expect(chips("To")).toHaveLength(20);
    expect(screen.getByText("At most 20 addresses in To.")).toBeInTheDocument();
  });

  it("refuses to send with no recipient or no text, and sends nothing", async () => {
    const user = userEvent.setup();
    const sent = captureSends("reply");
    await openPanel();
    await user.click(screen.getByRole("button", { name: `Remove ${DEFAULT_TO} from To` }));
    await user.click(sendButton());
    expect(screen.getByText("Add at least one recipient in To.")).toBeInTheDocument();
    expect(screen.getByText("Write a message before sending.")).toBeInTheDocument();
    expect(sent).toHaveLength(0);
  });
});

describe("sending", () => {
  it("sends, then shows the new message as the last card and clears the box", async () => {
    const user = userEvent.setup();
    const sent = captureSends("reply");
    await openPanel();
    await user.type(toField(), "extra@example.com");
    await user.type(ccField(), "cc@example.com");
    await user.type(textBox(), "Thanks, paid.");
    await user.click(sendButton());

    expect(await screen.findByText(/^Sent\./)).toBeInTheDocument();
    expect(sent).toHaveLength(1);
    expect(sent[0]!.body).toEqual({
      to: [DEFAULT_TO, "extra@example.com"],
      cc: ["cc@example.com"],
      text: "Thanks, paid.",
      in_reply_to_message_id: "thread-invoice-m1",
    });
    await waitFor(() => expect(screen.getAllByRole("article")).toHaveLength(2));
    const last = screen.getAllByRole("article").at(-1)!;
    expect(last).toHaveTextContent("Thanks, paid.");
    expect(within(last).getByText("You")).toBeInTheDocument();
    expect(textBox()).toHaveValue("");
    expect(chips("To")).toEqual([`Remove ${DEFAULT_TO} from To`]);
    expect(chips("Cc")).toEqual([]);
  });

  it("makes one request and one idempotency key per click, and a new key for the next click", async () => {
    const user = userEvent.setup();
    let calls = 0;
    const sent = captureSends("reply", async () => {
      calls += 1;
      if (calls > 1) return HttpResponse.json({ status: "sent", message_id: "x", thread: null });
      await new Promise((resolve) => setTimeout(resolve, 150));
      return apiError(502, "gmail_unavailable", "Gmail is down.");
    });
    await openPanel();
    await user.type(textBox(), "Hello");
    await user.dblClick(sendButton());
    await screen.findByText(/Gmail couldn.t be reached/);
    expect(sent).toHaveLength(1);
    await user.click(sendButton());
    await screen.findByText(/^Sent\./);
    expect(sent).toHaveLength(2);
    expect(sent[0]!.key).toBeTruthy();
    expect(sent[1]!.key).toBeTruthy();
    expect(sent[0]!.key).not.toEqual(sent[1]!.key);
  });

  it("disables the controls while the request runs and shows nothing as sent before the answer", async () => {
    const user = userEvent.setup();
    let release: (() => void) | undefined;
    const gate = new Promise<void>((resolve) => (release = resolve));
    server.use(
      http.post("/api/threads/:id/reply", async () => {
        await gate;
        return HttpResponse.json({ status: "sent", message_id: "x", thread: null });
      }),
    );
    await openPanel();
    await user.type(textBox(), "Hello");
    await user.click(sendButton());
    expect(screen.getByRole("button", { name: "Sending" })).toBeDisabled();
    expect(textBox()).toBeDisabled();
    expect(toField()).toBeDisabled();
    expect(screen.queryByText(/^Sent\./)).toBeNull();
    expect(textBox()).toHaveValue("Hello");
    await act(async () => release?.());
    expect(await screen.findByText(/^Sent\./)).toBeInTheDocument();
    expect(textBox()).not.toBeDisabled();
  });

  it("keeps the draft when the send fails, and says what happened", async () => {
    const user = userEvent.setup();
    captureSends("reply", () => apiError(502, "gmail_unavailable", "Gmail is down."));
    await openPanel();
    await user.type(textBox(), "Draft that must survive");
    await user.click(sendButton());
    expect(await screen.findByText(/Gmail couldn.t be reached, so nothing was sent/)).toBeInTheDocument();
    expect(textBox()).toHaveValue("Draft that must survive");
    expect(chips("To")).toHaveLength(1);
    expect(screen.queryByText(/^Sent\./)).toBeNull();
  });

  it("tells the owner a lost connection may still have sent the message", async () => {
    const user = userEvent.setup();
    server.use(http.post("/api/threads/:id/reply", () => HttpResponse.error()));
    await openPanel();
    await user.type(textBox(), "Maybe sent");
    await user.click(sendButton());
    expect(await screen.findByText(/can.t tell whether the message went out/)).toBeInTheDocument();
    expect(textBox()).toHaveValue("Maybe sent");
  });

  it("explains status unknown: it may have been sent, the draft is kept, check before resending", async () => {
    const user = userEvent.setup();
    captureSends("reply", () => HttpResponse.json({ status: "unknown", message_id: null, thread: null }));
    await openPanel();
    await user.type(textBox(), "Possibly delivered");
    await user.click(sendButton());
    const alert = await screen.findByRole("alert");
    expect(alert).toHaveTextContent(/may have been sent/);
    expect(alert).toHaveTextContent(/Check the thread/);
    expect(alert).toHaveTextContent(/before you send again/);
    expect(screen.queryByText(/^Sent\./)).toBeNull();
    expect(textBox()).toHaveValue("Possibly delivered");

    let reloads = 0;
    server.use(http.get("/api/threads/:id", () => { reloads += 1; return HttpResponse.json({ ...mockDb.threads.get(ID)!.summary, ...mockDb.threads.get(ID)!.detail }); }));
    await user.click(screen.getByRole("button", { name: "Reload thread to check" }));
    await waitFor(() => expect(reloads).toBe(1));
  });

  it("explains a duplicate send (409) and keeps the draft", async () => {
    const user = userEvent.setup();
    captureSends("reply", () => apiError(409, "duplicate_send", "Duplicate."));
    await openPanel();
    await user.type(textBox(), "Same again");
    await user.click(sendButton());
    expect(await screen.findByText(/already sent in the last minute, so it was not sent again/)).toBeInTheDocument();
    expect(textBox()).toHaveValue("Same again");
  });

  it("includes an address typed but not yet turned into a chip", async () => {
    const user = userEvent.setup();
    const sent = captureSends("reply");
    await openPanel();
    await user.type(ccField(), "late@example.com");
    await user.type(textBox(), "Hi");
    await user.click(sendButton());
    await screen.findByText(/^Sent\./);
    expect(sent[0]!.body.cc).toEqual(["late@example.com"]);
  });
});

describe("forward", () => {
  it("empties the recipients, says the server adds the message text and that attachments are not carried over", async () => {
    const user = userEvent.setup();
    setMessages([message(1), message(2)]);
    await openPanel();
    const toggle = screen.getByRole("switch", { name: "Forward" });
    expect(toggle).toHaveAttribute("aria-checked", "false");
    await user.click(toggle);
    expect(toggle).toHaveAttribute("aria-checked", "true");
    expect(screen.queryByRole("button", { name: /^Remove .* from To$/ })).toBeNull();
    expect(screen.getByText(/text of the message you choose is added/i)).toHaveTextContent(/Attachments are not carried over/);
    expect(screen.getByLabelText("Your note (optional)")).toBeInTheDocument();
    await user.click(toggle);
    expect(chips("To")).toEqual([`Remove ${DEFAULT_TO} from To`]);
  });

  it("forwards the newest message by default, with an empty note allowed", async () => {
    const user = userEvent.setup();
    setMessages([message(1), message(2)]);
    const sent = captureSends("forward");
    await openPanel();
    await user.click(screen.getByRole("switch", { name: "Forward" }));
    await user.click(sendButton());
    expect(screen.getByText("Add at least one recipient in To.")).toBeInTheDocument();
    await user.type(toField(), "friend@example.com");
    await user.click(sendButton());
    await screen.findByText(/^Sent\./);
    expect(sent[0]!.body).toEqual({ to: ["friend@example.com"], cc: [], text: "", message_id: "m2" });
  });

  it("forwards the message chosen on its card", async () => {
    const user = userEvent.setup();
    setMessages([message(1), message(2)]);
    const sent = captureSends("forward");
    await openPanel();
    await user.click(screen.getByRole("button", { name: "Forward this message from Person 1 <p1@example.com>" }));
    expect(screen.getByRole("switch", { name: "Forward" })).toHaveAttribute("aria-checked", "true");
    expect(screen.getByLabelText("Message to forward")).toHaveValue("m1");
    await waitFor(() => expect(toField()).toHaveFocus());
    await user.type(toField(), "friend@example.com");
    await user.type(screen.getByLabelText("Your note (optional)"), "FYI");
    await user.click(sendButton());
    await screen.findByText(/^Sent\./);
    expect(sent[0]!.body).toMatchObject({ message_id: "m1", text: "FYI", to: ["friend@example.com"] });
  });
});

describe("focus request", () => {
  it("puts the cursor in the message box for Reply, every time the nonce changes", async () => {
    const user = userEvent.setup();
    await openPanel({ initialFocus: { target: "reply", nonce: 1 } });
    await waitFor(() => expect(textBox()).toHaveFocus());
    await user.click(toField());
    expect(textBox()).not.toHaveFocus();
    await user.click(screen.getByRole("button", { name: "ask reply" }));
    expect(textBox()).toHaveFocus();
    await user.click(screen.getByRole("button", { name: "ask reply" }));
    expect(textBox()).toHaveFocus();
  });

  it("switches to forward and focuses To for Forward, and back to reply for Reply", async () => {
    const user = userEvent.setup();
    await openPanel({ initialFocus: { target: "forward", nonce: 1 } });
    await waitFor(() => expect(toField()).toHaveFocus());
    expect(screen.getByRole("switch", { name: "Forward" })).toHaveAttribute("aria-checked", "true");
    expect(screen.queryByRole("button", { name: /^Remove .* from To$/ })).toBeNull();

    await user.click(screen.getByRole("button", { name: "ask reply" }));
    expect(screen.getByRole("switch", { name: "Forward" })).toHaveAttribute("aria-checked", "false");
    expect(textBox()).toHaveFocus();

    await user.click(screen.getByRole("button", { name: "ask forward" }));
    expect(screen.getByRole("switch", { name: "Forward" })).toHaveAttribute("aria-checked", "true");
    expect(toField()).toHaveFocus();
    await user.click(screen.getByLabelText("Your note (optional)"));
    await user.click(screen.getByRole("button", { name: "ask forward" }));
    expect(toField()).toHaveFocus();
  });

  it("does not steal focus when opened without a request", async () => {
    await openPanel();
    expect(document.body).toHaveFocus();
  });
});

describe("drafts", () => {
  it("survives a background refresh of the inbox and of the thread", async () => {
    const user = userEvent.setup();
    await openPanel();
    await user.type(toField(), "keep@example.com{Enter}");
    await user.type(textBox(), "Half written");
    let loads = 0;
    server.use(http.get("/api/threads/:id", () => { loads += 1; return HttpResponse.json({ ...mockDb.threads.get(ID)!.summary, ...mockDb.threads.get(ID)!.detail }); }));
    await user.click(screen.getByRole("button", { name: "refresh" }));
    await waitFor(() => expect(loads).toBe(1));
    expect(textBox()).toHaveValue("Half written");
    expect(chips("To")).toEqual([DEFAULT_TO, "keep@example.com"].map((a) => `Remove ${a} from To`));
  });

  it("is kept when the thread closes, with a note, and comes back when it opens again", async () => {
    const user = userEvent.setup();
    await openPanel();
    await user.type(textBox(), "Do not lose me");
    await user.click(screen.getByRole("button", { name: "Close thread" }));
    expect(await screen.findByText("Draft kept")).toBeInTheDocument();
    await user.click(screen.getByRole("button", { name: "toggle thread" }));
    await screen.findByLabelText("To");
    expect(textBox()).toHaveValue("Do not lose me");
    expect(screen.getByText("Restored your unsent draft.")).toBeInTheDocument();
  });

  it("keeps the reply and the forward drafts apart", async () => {
    const user = userEvent.setup();
    await openPanel();
    await user.type(textBox(), "reply text");
    await user.click(screen.getByRole("switch", { name: "Forward" }));
    await user.type(screen.getByLabelText("Your note (optional)"), "forward note");
    await user.click(screen.getByRole("switch", { name: "Forward" }));
    expect(textBox()).toHaveValue("reply text");
  });

  it("says nothing when there is no draft", async () => {
    const user = userEvent.setup();
    await openPanel();
    await user.click(screen.getByRole("button", { name: "Close thread" }));
    await new Promise((resolve) => setTimeout(resolve, 20));
    expect(screen.queryByText("Draft kept")).toBeNull();
  });
});

describe("accessibility", () => {
  it("has no violations with messages, the reply box and the forward form", async () => {
    const user = userEvent.setup();
    setMessages(Array.from({ length: 8 }, (_, index) => message(index + 1, { quoted_text: index === 7 ? "> quoted" : "" })));
    const { container } = await openPanel();
    expect(await axe(container)).toHaveNoViolations();
    await user.click(screen.getByRole("switch", { name: "Forward" }));
    await user.type(toField(), "nope{Enter}");
    expect(await axe(container)).toHaveNoViolations();
  });
});
