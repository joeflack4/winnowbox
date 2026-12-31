import { afterEach, describe, expect, it, vi } from "vitest";
import { api, ApiError } from "@/api/client";
import { askModel, LocalAiError } from "./client";
import type * as Client from "./client";
import { runJob, type LocalJob } from "./jobs";

vi.mock("./client", async (original) => ({ ...(await original<typeof Client>()), askModel: vi.fn() }));

const job = { id: "j1", emails: [], request: { system: "s", user: "u", answer_schema: {}, max_tokens: 100 } } as unknown as LocalJob;
const config = JSON.stringify({ kind: "ollama", port: 11434, model: "m" });

afterEach(() => {
  vi.useRealTimers();
  vi.restoreAllMocks();
  vi.mocked(askModel).mockReset();
  window.localStorage.clear();
});

describe("a job for the model on this computer", () => {
  it("sends the model nothing when Stop came while the job was being made", async () => {
    window.localStorage.setItem("winnowbox:local-ai", config);
    const post = vi.spyOn(api, "post").mockResolvedValue({});
    const stopped = new AbortController();
    stopped.abort();
    await expect(runJob(job, stopped.signal)).resolves.toMatchObject({ problem: "cancelled" });
    expect(askModel).not.toHaveBeenCalled();
    expect(post.mock.calls.map((call) => call[0])).toEqual(["/api/local-ai/jobs/j1/cancel"]);
  });

  it("tells the server it was these emails the model couldn't do, so that Classify asks them one at a time", async () => {
    window.localStorage.setItem("winnowbox:local-ai", config);
    const post = vi.spyOn(api, "post").mockResolvedValue({});
    vi.mocked(askModel).mockRejectedValue(new LocalAiError("too_long"));
    await runJob(job, undefined, true);
    await runJob(job); // a skill's job: nothing changes for it
    const reasons = post.mock.calls.filter((call) => call[0].endsWith("/cancel")).map((call) => call[1]);
    expect(reasons).toEqual([{ reason: "unusable" }, { reason: "failed" }]);
  });

  it("sends no beat for a job that was stopped before it arrived, and shows no error for it", async () => {
    window.localStorage.setItem("winnowbox:local-ai", config);
    // As the server answers when the job is dropped first and the beat comes after.
    const post = vi.spyOn(api, "post").mockImplementation((path) => (path.endsWith("/alive") ? Promise.reject(new ApiError(404, "not_found", "That request has ended.")) : Promise.resolve({})));
    const stopped = new AbortController();
    stopped.abort();
    await expect(runJob(job, stopped.signal, true)).resolves.toMatchObject({ problem: "cancelled", words: null });
    expect(post.mock.calls.map((call) => call[0])).toEqual(["/api/local-ai/jobs/j1/cancel"]);
  });

  it("goes on through a missed beat, and ends with the reason when the server has no such job", async () => {
    window.localStorage.setItem("winnowbox:local-ai", config);
    vi.useFakeTimers();
    let beats = 0;
    vi.spyOn(api, "post").mockImplementation((path) => {
      if (!path.endsWith("/alive")) return Promise.reject(new ApiError(404, "not_found", "gone"));
      beats += 1;
      return Promise.reject(beats === 1 ? new ApiError(0, "network", "offline") : new ApiError(404, "not_found", "That request has ended."));
    });
    let signal: AbortSignal | undefined;
    vi.mocked(askModel).mockImplementation((...args) => {
      signal = args[4];
      return new Promise((_resolve, reject) => args[4].addEventListener("abort", () => reject(new Error("aborted"))));
    });
    const done = runJob(job);
    await vi.advanceTimersByTimeAsync(60_000);
    expect(signal?.aborted).toBe(false);
    await vi.advanceTimersByTimeAsync(60_000);
    await expect(done).resolves.toMatchObject({ words: "That request has ended.", problem: null, result: null });
  });
});
