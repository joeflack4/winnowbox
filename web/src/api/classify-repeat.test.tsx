import { renderHook, waitFor, act } from "@testing-library/react";
import { http, HttpResponse } from "msw";
import { describe, expect, it } from "vitest";
import { Providers } from "@/app/providers";
import { runStartedToast } from "@/features/inbox/commands";
import { buildPatch } from "@/mocks/fixtures";
import { mockDb } from "@/mocks/handlers";
import { server } from "@/mocks/server";
import { useClassifyAll, useRunAction } from "./mutations";

const empty = () => buildPatch(mockDb, [], []);
const run = (id: string, threadIds: string[]) => ({
  id,
  action_id: null,
  kind: "skill",
  status: "running",
  thread_ids: threadIds,
  session_url: null,
  skill: "classify-emails",
  question: null,
  postings: null,
  outcome: null,
  error: null,
  created_at: "2026-12-16T10:00:00Z",
  updated_at: "2026-12-16T10:00:00Z",
  finished_at: null,
});

describe("Classify repeats while the server says threads remain", () => {
  it("classify all repeats with a new key each time until remaining is 0", async () => {
    const keys: string[] = [];
    const left = [250, 100, 0];
    server.use(
      http.post("/api/classify-all", ({ request }) => {
        keys.push(request.headers.get("Idempotency-Key") ?? "");
        const remaining = left[keys.length - 1] ?? 0;
        return HttpResponse.json(
          { runs: [run(`run_${keys.length}`, [`t${keys.length}`])], archived: [], inbox_patch: empty(), remaining },
          { status: 202 },
        );
      }),
    );
    const { result } = renderHook(() => useClassifyAll(), { wrapper: Providers });
    let data: Awaited<ReturnType<typeof result.current.mutateAsync>> | undefined;
    await act(async () => {
      data = await result.current.mutateAsync();
    });
    expect(keys).toHaveLength(3);
    expect(new Set(keys).size).toBe(3);
    expect(data?.remaining).toBe(0);
    expect(data?.runs.map((r) => r.id)).toEqual(["run_1", "run_2", "run_3"]);
  });

  it("stops when a request makes no progress", async () => {
    let calls = 0;
    server.use(
      http.post("/api/classify-all", () => {
        calls += 1;
        return HttpResponse.json({ runs: [], archived: [], inbox_patch: empty(), remaining: 40 }, { status: 202 });
      }),
    );
    const { result } = renderHook(() => useClassifyAll(), { wrapper: Providers });
    await act(async () => {
      await result.current.mutateAsync();
    });
    expect(calls).toBe(2); // the first answer, one repeat with no progress, then stop
  });

  it("stops on an error and keeps what was done", async () => {
    let calls = 0;
    server.use(
      http.post("/api/classify-all", () => {
        calls += 1;
        if (calls === 2) return HttpResponse.json({ error: { code: "fire_limit", message: "Hourly limit." } }, { status: 429 });
        return HttpResponse.json({ runs: [run("run_1", ["t1"])], archived: [], inbox_patch: empty(), remaining: 10 }, { status: 202 });
      }),
    );
    const { result } = renderHook(() => useClassifyAll(), { wrapper: Providers });
    await act(async () => {
      await result.current.mutateAsync().catch(() => undefined);
    });
    await waitFor(() => expect(result.current.isError).toBe(true));
    expect(calls).toBe(2);
  });

  it("row and bulk classify send only the threads not yet handled", async () => {
    const bodies: string[][] = [];
    server.use(
      http.post("/api/actions/:id/run", async ({ request }) => {
        const body = (await request.json()) as { thread_ids: string[] };
        bodies.push(body.thread_ids);
        const first = bodies.length === 1;
        return HttpResponse.json(
          { runs: [run(`run_${bodies.length}`, body.thread_ids.slice(0, 2))], archived: [], inbox_patch: empty(), remaining: first ? 2 : 0 },
          { status: 202 },
        );
      }),
    );
    const { result } = renderHook(() => useRunAction(), { wrapper: Providers });
    await act(async () => {
      await result.current.mutateAsync({ action_id: "a", thread_ids: ["t1", "t2", "t3", "t4"], section_key: "uncategorized" });
    });
    expect(bodies).toEqual([["t1", "t2", "t3", "t4"], ["t3", "t4"]]);
  });

  it("a skill taken one call at a time sends each email left with its own section, and stops at a failed run", async () => {
    const sent: { thread_ids: string[]; section_key: string }[] = [];
    server.use(
      http.post("/api/actions/:id/run", async ({ request }) => {
        const body = (await request.json()) as { thread_ids: string[]; section_key: string };
        sent.push({ thread_ids: body.thread_ids, section_key: body.section_key });
        const one = run(`run_${sent.length}`, body.thread_ids.slice(0, 1));
        return HttpResponse.json(
          { runs: [sent.length === 2 ? { ...one, status: "failed" } : one], archived: [], inbox_patch: empty(), remaining: body.thread_ids.length - 1 },
          { status: 202 },
        );
      }),
    );
    const { result } = renderHook(() => useRunAction(), { wrapper: Providers });
    let left = 0;
    await act(async () => {
      const sections = { t1: "a", t2: "b", t3: "b" };
      left = (await result.current.mutateAsync({ action_id: "a", thread_ids: ["t1", "t2", "t3"], section_key: "a", sections })).remaining;
    });
    expect(sent).toEqual([
      { thread_ids: ["t1", "t2", "t3"], section_key: "a" },
      { thread_ids: ["t2", "t3"], section_key: "b" },
    ]);
    expect(left).toBe(1); // said to the person, not dropped
  });

  it("on the person's own AI, goes past an answer it can't use, stops after three in a row, and keeps what was done", async () => {
    const bad = (id: string, threads: string[]) => ({ ...run(id, threads), status: "failed", error: { code: "ai_refused", message: "No." } });
    const skips: string[][] = [];
    server.use(
      http.post("/api/classify-all", async ({ request }) => {
        const body = (await request.json()) as { skip_thread_ids?: string[] };
        skips.push(body.skip_thread_ids ?? []);
        const n = skips.length;
        const answer = { archived: [], inbox_patch: empty(), remaining: 20, ai: "own:OpenAI" };
        if (n === 1) return HttpResponse.json({ ...answer, runs: [bad("run_1", ["t1", "t2"])], retry_thread_ids: ["t1", "t2"] }, { status: 202 });
        return HttpResponse.json({ ...answer, runs: [bad(`run_${n}`, [`t${n - 1}`])] }, { status: 202 });
      }),
    );
    const { result } = renderHook(() => useClassifyAll(), { wrapper: Providers });
    let data: Awaited<ReturnType<typeof result.current.mutateAsync>> | undefined;
    await act(async () => {
      data = await result.current.mutateAsync();
    });
    expect(skips).toEqual([[], [], ["t1"]]); // the two that shared a call are asked about again
    expect(data?.stopped).toContain("3 answers in a row");
    expect(data?.runs).toHaveLength(3);
  });

  it("on a model on this computer, what it can't do with email that gives orders doesn't count as three in a row", async () => {
    let calls = 0;
    server.use(
      http.post("/api/classify-all", () => {
        calls += 1;
        const bad = { ...run(`run_${calls}`, [`t${calls}`]), status: "failed", error: { code: "result_invalid", message: "No." } };
        // Four such requests come first, as the server sends them, and then the ordinary mail.
        return HttpResponse.json({ runs: [bad], archived: [], inbox_patch: empty(), remaining: calls < 6 ? 6 - calls : 0, ai: "own:Your computer", apart: calls <= 4 }, { status: 202 });
      }),
    );
    const { result } = renderHook(() => useClassifyAll(), { wrapper: Providers });
    let data: Awaited<ReturnType<typeof result.current.mutateAsync>> | undefined;
    await act(async () => {
      data = await result.current.mutateAsync();
    });
    expect([calls, data?.stopped]).toEqual([6, undefined]);
  });

  it("Stop makes no further request, and an error half-way says what was done", async () => {
    let calls = 0;
    let stop: () => void = () => {};
    server.use(
      http.post("/api/classify-all", () => {
        calls += 1;
        if (calls === 1) stop();
        if (calls === 3) return HttpResponse.json({ error: { code: "rate_limited", message: "Slow down." } }, { status: 429 });
        return HttpResponse.json(
          { runs: [{ ...run(`run_${calls}`, [`t${calls}`]), status: "completed" }], archived: [], inbox_patch: empty(), remaining: 30, ai: "own:OpenAI" },
          { status: 202 },
        );
      }),
    );
    const { result } = renderHook(() => useClassifyAll(), { wrapper: Providers });
    stop = () => result.current.stop();
    let data: Awaited<ReturnType<typeof result.current.mutateAsync>> | undefined;
    await act(async () => {
      data = await result.current.mutateAsync();
    });
    expect([calls, data?.stopped, data?.runs.length]).toEqual([1, "You stopped it.", 1]);
    stop = () => {};
    await act(async () => {
      data = await result.current.mutateAsync();
    });
    expect([calls, data?.stopped, data?.runs.length]).toEqual([3, "Slow down.", 1]);
  });

  it("says a click finished when an email was refused, and names the model when every request was", () => {
    const done = { ...run("run_1", ["t1", "t2"]), status: "completed", outcome: { applied: 2, skipped: 0, failed: 0 } };
    const refused = { ...run("run_2", ["t3"]), status: "failed", error: { code: "ai_refused", message: "No." } };
    const data = { archived: [], inbox_patch: empty(), remaining: 0, ai: "own:OpenAI" };
    const one = runStartedToast("Classify all", { ...data, runs: [done, refused] } as never, false, () => "Rent");
    expect(one.title).toBe("Classify all finished");
    expect(one.description).toContain("2 suggestions to confirm. 1 not sorted (Rent)");
    expect(one.description).not.toContain("done");
    const all = runStartedToast("Classify all", { ...data, runs: [refused, { ...refused, id: "run_3" }] } as never);
    expect(all.title).toBe("Classify all stopped");
    expect(all.description).toContain("the model may be wrong. Check it in Settings");
  });

  it("stops at about twice the requests it said, and says what is left", async () => {
    let calls = 0;
    server.use(
      http.post("/api/classify-all", () => {
        calls += 1;
        return HttpResponse.json(
          { runs: [{ ...run(`run_${calls}`, [`t${calls}`]), status: "completed" }], archived: [], inbox_patch: empty(), remaining: 30, ai: "own:OpenAI" },
          { status: 202 },
        );
      }),
    );
    const { result } = renderHook(() => useClassifyAll(), { wrapper: Providers });
    let data: Awaited<ReturnType<typeof result.current.mutateAsync>> | undefined;
    await act(async () => {
      data = await result.current.mutateAsync(4);
    });
    expect(calls).toBe(4);
    expect(runStartedToast("Classify all", data!).description).toContain("so it stopped. 30 emails were not reached.");
  });
});
