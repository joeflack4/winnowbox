import { act, screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { http, HttpResponse } from "msw";
import { axe } from "vitest-axe";
import { beforeAll, describe, expect, it, vi } from "vitest";
import type { Posting, PipelineStep } from "@/api/models";
import { ACTION_ID, LABEL, THREAD, makeRun } from "@/mocks/fixtures";
import { apiError, mockDb } from "@/mocks/handlers";
import { server } from "@/mocks/server";
import { installDomPolyfills, renderWithApp } from "@/mocks/test-utils";
import { JobPanel } from "./JobPanel";

beforeAll(installDomPolyfills);

const postings: Posting[] = [
  { number: 1, title: "Staff Engineer", company: "Foxglove", url: "https://example.com/jobs/1" },
  { number: 2, title: "Platform Lead", company: null, url: "https://example.com/jobs/2" },
  { number: 3, title: "Odd Link", company: "Acme", url: "javascript:alert(1)" },
];

function setKnown(list: Posting[] | null) {
  mockDb.threads.get(THREAD.staff)!.detail.known_postings = list;
}

interface Recorded {
  path: string;
  key: string | null;
  body: Record<string, unknown>;
}

function record(): Recorded[] {
  const seen: Recorded[] = [];
  server.events.on("request:start", async ({ request }) => {
    if (request.method === "GET") return;
    seen.push({ path: new URL(request.url).pathname, key: request.headers.get("Idempotency-Key"), body: (await request.clone().json()) as Record<string, unknown> });
  });
  return seen;
}

function setup({ runnerReady = true, withList = true }: { runnerReady?: boolean; withList?: boolean } = {}) {
  const thread = mockDb.threads.get(THREAD.staff)!.summary;
  const apply = mockDb.actions.find((action) => action.key === "apply-to-jobs")!;
  const list = mockDb.actions.find((action) => action.key === "list-job-postings") ?? null;
  const onClose = vi.fn();
  const requests = record();
  const view = renderWithApp(
    <JobPanel
      thread={thread}
      sectionKey={LABEL.job}
      action={apply}
      listPostingsAction={withList ? list : null}
      runnerReady={runnerReady}
      onClose={onClose}
    />,
  );
  return { ...view, onClose, requests };
}

const start = () => screen.getByRole("button", { name: "Start" });
const jobsInput = () => screen.getByLabelText(/Or type names or numbers/);
const thresholdInput = () => screen.getByLabelText(/Minimum fit/);
const summary = () => screen.getByText(/^Claude will run/);
const radios = () => screen.getAllByRole("radio").map((radio) => radio.closest("label")?.textContent);

async function ready() {
  await screen.findByRole("dialog", { name: "Apply to jobs" });
  await waitFor(() => expect(screen.getAllByRole("radio").length).toBeGreaterThan(2));
  await waitFor(() => expect(screen.queryByText(/Loading this email/)).toBeNull());
}

describe("what to run", () => {
  it("lists Full pipeline, Fit analysis only, then the API's steps in position order", async () => {
    const steps: PipelineStep[] = [
      { position: 3, key: "build-demos", label: "Build the demos", skill: "implement-job-hunt-demos" },
      { position: 1, key: "resume", label: "Tailored resume, cover letter and fit analysis", skill: "job-fit-analysis" },
      { position: 2, key: "demo-plans", label: "Demo plans", skill: "job-hunt-demo-project-plans" },
    ];
    server.use(http.get("/api/pipeline-steps", () => HttpResponse.json(steps)));
    setup();
    await ready();
    expect(radios()).toEqual(["Full pipeline", "Fit analysis only", "1. Tailored resume, cover letter and fit analysis", "2. Demo plans", "3. Build the demos"]);
    expect(screen.getByRole("radio", { name: "Full pipeline" })).toBeChecked();
  });

  it("starts the full pipeline by default with nothing else set", async () => {
    const user = userEvent.setup();
    const { requests, onClose } = setup();
    await ready();
    expect(summary()).toHaveTextContent("Claude will run the full pipeline for the job in this email. If Claude finds several, it will stop and ask you which.");
    await user.click(start());
    await waitFor(() => expect(onClose).toHaveBeenCalledTimes(1));
    expect(requests).toHaveLength(1);
    expect(requests[0]).toMatchObject({
      path: `/api/actions/${ACTION_ID.apply}/run`,
      body: { thread_ids: [THREAD.staff], section_key: LABEL.job, args: { mode: "full" } },
    });
    expect(requests[0]!.key).toBeTruthy();
  });

  it("starts one step, or the fit analysis only, with jobs and a threshold", async () => {
    const user = userEvent.setup();
    const { requests } = setup();
    await ready();
    await user.click(screen.getByRole("radio", { name: "2. Demo plans" }));
    await user.type(jobsInput(), "2,  Acme   Engineer, 2");
    await user.type(thresholdInput(), "7");
    expect(summary()).toHaveTextContent(
      "Claude will run only the step “Demo plans” for jobs #2 and “Acme Engineer” in this email, skipping any that fit below 7 out of 10.",
    );
    await user.click(start());
    await waitFor(() => expect(requests).toHaveLength(1));
    expect(requests[0]!.body.args).toEqual({ mode: "step", step: "demo-plans", jobs: ["2", "Acme Engineer"], threshold: 7 });
  });

  it("sends fit_analysis as the step for Fit analysis only", async () => {
    const user = userEvent.setup();
    const { requests } = setup();
    await ready();
    await user.click(screen.getByRole("radio", { name: "Fit analysis only" }));
    await user.type(thresholdInput(), "5");
    await user.click(start());
    await waitFor(() => expect(requests).toHaveLength(1));
    expect(requests[0]!.body.args).toEqual({ mode: "step", step: "fit_analysis", threshold: 5 });
  });

  it("changes the choice with the arrow keys", async () => {
    const user = userEvent.setup();
    setup();
    await ready();
    screen.getByRole("radio", { name: "Full pipeline" }).focus();
    await user.keyboard("{ArrowDown}");
    expect(screen.getByRole("radio", { name: "Fit analysis only" })).toBeChecked();
  });
});

describe("the rules of section 10.7, checked here first", () => {
  it("refuses more than 10 jobs", async () => {
    const user = userEvent.setup();
    const { requests } = setup();
    await ready();
    await user.type(jobsInput(), "1,2,3,4,5,6,7,8,9,10,11");
    expect(start()).toBeDisabled();
    expect(screen.getByText("At most 10 jobs.")).toBeInTheDocument();
    await user.clear(jobsInput());
    await user.type(jobsInput(), "1,2,3,4,5,6,7,8,9,10");
    expect(start()).toBeEnabled();
    expect(requests).toHaveLength(0);
  });

  it("refuses 'no jobs, no minimum fit' when the email lists several postings, and allows a choice or a threshold", async () => {
    const user = userEvent.setup();
    setKnown(postings.slice(0, 2));
    setup();
    await ready();
    expect(start()).toBeDisabled();
    expect(screen.getByText("Choose jobs or set a minimum fit.")).toBeInTheDocument();

    await user.type(thresholdInput(), "6");
    expect(start()).toBeEnabled();
    expect(summary()).toHaveTextContent("for up to 10 jobs in this email that fit at least 6 out of 10");
    await user.clear(thresholdInput());
    expect(start()).toBeDisabled();

    await user.click(screen.getByRole("checkbox", { name: /Platform Lead/ }));
    expect(start()).toBeEnabled();
    expect(summary()).toHaveTextContent("for job #2 in this email");
  });

  it("allows 'no jobs, no minimum fit' when the email lists exactly one posting", async () => {
    setKnown(postings.slice(0, 1));
    setup();
    await ready();
    expect(start()).toBeEnabled();
    expect(summary()).toHaveTextContent("for the one job posting in this email");
  });

  it.each(["0", "11", "abc", "2.5"])("refuses the minimum fit %s", async (value) => {
    const user = userEvent.setup();
    setup();
    await ready();
    await user.type(thresholdInput(), value);
    expect(start()).toBeDisabled();
    expect(thresholdInput()).toHaveAttribute("aria-invalid", "true");
    expect(screen.getByRole("alert")).toHaveTextContent("Minimum fit must be a whole number from 1 to 10");
  });

  it("says why Start is off when Claude is not connected", async () => {
    setup({ runnerReady: false });
    await ready();
    expect(start()).toBeDisabled();
    expect(screen.getByText(/Claude is not connected/)).toBeInTheDocument();
  });

  it("shows the server's answer when it refuses what the browser allowed, and stays open", async () => {
    const user = userEvent.setup();
    server.use(http.post("/api/actions/:id/run", () => apiError(422, "job_request_invalid", "Choose jobs or set a minimum fit")));
    const { onClose } = setup();
    await ready();
    await user.click(start());
    expect(await screen.findByRole("alert")).toHaveTextContent("Choose jobs or set a minimum fit");
    expect(onClose).not.toHaveBeenCalled();
    expect(start()).toBeEnabled();
  });
});

describe("known postings", () => {
  it("shows a checklist of the postings, with full addresses, and only web addresses as links", async () => {
    const user = userEvent.setup();
    setKnown(postings);
    const { requests } = setup();
    await ready();
    const list = screen.getByRole("list", { name: "Job postings found in this email" });
    expect(within(list).getAllByRole("checkbox")).toHaveLength(3);
    const link = within(list).getByRole("link", { name: "https://example.com/jobs/1" });
    expect(link).toHaveAttribute("rel", "noopener noreferrer");
    expect(within(list).getAllByRole("link")).toHaveLength(2);
    expect(within(list).getByText("javascript:alert(1)").closest("a")).toBeNull();

    await user.click(within(list).getByRole("checkbox", { name: /Staff Engineer/ }));
    await user.click(within(list).getByRole("checkbox", { name: /Platform Lead/ }));
    await user.type(jobsInput(), "Other role, 2");
    expect(summary()).toHaveTextContent("jobs #1, #2 and “Other role”");
    await user.click(start());
    await waitFor(() => expect(requests).toHaveLength(1));
    expect(requests[0]!.body.args).toEqual({ mode: "full", jobs: ["1", "2", "Other role"] });
  });

  it("runs List job postings first, tracks it, and shows the checklist when the list is ready", async () => {
    const user = userEvent.setup();
    const { requests, onClose } = setup();
    await ready();
    expect(screen.getByText(/No job list for this email yet/)).toBeInTheDocument();
    await user.click(screen.getByRole("button", { name: "List job postings first" }));
    await waitFor(() => expect(requests).toHaveLength(1));
    expect(requests[0]).toMatchObject({
      path: `/api/actions/${ACTION_ID.listPostings}/run`,
      body: { thread_ids: [THREAD.staff], section_key: LABEL.job },
    });
    expect(requests[0]!.body.args).toBeNull();
    expect(await screen.findByRole("status", { name: "" })).toHaveTextContent(/Listing the postings/);
    expect(onClose).not.toHaveBeenCalled();
    expect(screen.getByRole("button", { name: "List job postings first" })).toBeDisabled();

    const run = mockDb.runs[0]!;
    run.status = "completed";
    run.postings = postings.slice(0, 2);
    setKnown(postings.slice(0, 2));
    expect(await screen.findByText("The list is ready. Tick the jobs you want.", {}, { timeout: 6000 })).toBeInTheDocument();
    expect(await screen.findByRole("checkbox", { name: /Staff Engineer/ })).toBeInTheDocument();
  }, 12000);

  it("has no List job postings button when the owner has no such action", async () => {
    setup({ withList: false });
    await ready();
    expect(screen.queryByRole("button", { name: /first$/ })).toBeNull();
  });

  it("disables List job postings with Claude off", async () => {
    setup({ runnerReady: false });
    await ready();
    expect(screen.getByRole("button", { name: "List job postings first" })).toBeDisabled();
  });
});

describe("needs_input", () => {
  it("shows the question and the postings, and starting again sends the choice", async () => {
    const user = userEvent.setup();
    mockDb.runs.push(
      makeRun({
        id: "run_wait",
        action_id: ACTION_ID.apply,
        thread_ids: [THREAD.staff],
        status: "needs_input",
        question: "I found two jobs. Which should I apply to?",
        postings: postings.slice(0, 2),
      }),
    );
    const { requests, onClose } = setup();
    await ready();
    const note = await screen.findByRole("region", { name: "Claude needs your choice" });
    await within(note).findByText("I found two jobs. Which should I apply to?");
    expect(within(note).getByText(/1\. Staff Engineer/)).toBeInTheDocument();
    expect(within(note).getByText(/2\. Platform Lead/)).toBeInTheDocument();

    const choose = await screen.findByRole("checkbox", { name: /Platform Lead/ });
    await user.click(choose);
    await user.click(start());
    await waitFor(() => expect(onClose).toHaveBeenCalled());
    expect(requests).toHaveLength(1);
    expect(requests[0]!.body.args).toEqual({ mode: "full", jobs: ["2"] });
  });

  it("blocks Start while Claude is already working on this email", async () => {
    mockDb.runs.push(makeRun({ id: "run_busy", action_id: ACTION_ID.apply, thread_ids: [THREAD.staff], status: "running" }));
    setup();
    await ready();
    await waitFor(() => expect(start()).toBeDisabled());
    expect(screen.getByText(/already working on this email/)).toBeInTheDocument();
  });
});

describe("one click, one request", () => {
  it("disables Start while it runs, sends once, and uses a new key per click", async () => {
    const user = userEvent.setup();
    let release: (() => void) | undefined;
    const gate = new Promise<void>((resolve) => (release = resolve));
    let calls = 0;
    server.use(
      http.post("/api/actions/:id/run", async () => {
        calls += 1;
        if (calls === 1) {
          await gate;
          return apiError(502, "runner_unavailable", "Claude could not be reached.");
        }
        return HttpResponse.json({ runs: [makeRun({ id: "r2" })], archived: [], inbox_patch: { labels: mockDb.labels, sections: [], threads: {}, removed_thread_ids: [] } }, { status: 202 });
      }),
    );
    const { requests, onClose } = setup();
    await ready();
    await user.dblClick(start());
    expect(screen.getByRole("button", { name: "Start" })).toBeDisabled();
    expect(onClose).not.toHaveBeenCalled();
    await act(async () => release?.());
    expect(await screen.findByRole("alert")).toHaveTextContent("Claude could not be reached.");
    expect(requests).toHaveLength(1);

    await user.click(start());
    await waitFor(() => expect(onClose).toHaveBeenCalled());
    expect(requests).toHaveLength(2);
    expect(requests[0]!.key).not.toEqual(requests[1]!.key);
  });
});

describe("accessibility", () => {
  it("has no violations, empty and with postings and a problem showing", async () => {
    const user = userEvent.setup();
    setKnown(postings);
    setup();
    await ready();
    const check = () => axe(document.body, { rules: { region: { enabled: false } } });
    expect(await check()).toHaveNoViolations();
    await user.type(thresholdInput(), "99");
    expect(await check()).toHaveNoViolations();
  });
});
