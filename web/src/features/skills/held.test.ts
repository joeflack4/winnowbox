import { QueryClient } from "@tanstack/react-query";
import { expect, test, vi } from "vitest";
import { sessionQuery } from "@/api/hooks";
import { queryKeys } from "@/api/keys";
import type { RunsStarted } from "@/api/models";
import { answerGeneration, holdAnswers, useHeldAnswer } from "./held";
import { renderHook } from "@testing-library/react";

const data = {
  runs: [{ id: "r1", thread_ids: ["t"], thread_subjects: ["S"] }],
  answers: { r1: { type: "text", text: "private" } },
} as unknown as RunsStarted;
const session = (email: string) => ({ csrf_token: "c", mailbox_id: null, user: { email, must_change_password: false, features: ["inbox"] }, mode: {} });
const answers = (status: number, body: unknown) =>
  vi.stubGlobal("fetch", async () => new Response(JSON.stringify(body), { status, headers: { "Content-Type": "application/json" } }));
const held = () => renderHook(() => useHeldAnswer("r1")).result.current;

test("answers are forgotten when another person signs in, and when the session ends", async () => {
  const client = new QueryClient({ defaultOptions: { queries: { retry: false } } });
  client.setQueryData(queryKeys.session, session("owner@example.com"));
  const ask = () => client.fetchQuery({ ...sessionQuery(client), staleTime: 0 });

  for (const [status, body] of [[200, session("sam@example.com")], [401, { error: { code: "unauthorized", message: "Sign in required" } }]] as const) {
    holdAnswers(data);
    const before = answerGeneration();
    expect(held()).toBeDefined();
    answers(status, body);
    await ask().catch(() => undefined);
    expect(held()).toBeUndefined();
    expect(answerGeneration()).toBeGreaterThan(before); // so an answer still on its way is dropped
  }
});
