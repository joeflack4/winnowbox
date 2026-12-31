import { QueryClient } from "@tanstack/react-query";
import { expect, test, vi } from "vitest";
import { queryKeys } from "@/api/keys";
import type { Action } from "@/api/models";
import { confirmAiSkill } from "./aiNotice";

test("a library skill isn't run when it can't be checked whether its emails go to an AI", async () => {
  const client = new QueryClient({ defaultOptions: { queries: { retry: false } } });
  client.setQueryData(queryKeys.actions, [
    { id: "lib", skill: "winnowbox:find-dates" },
    { id: "own", skill: "my-skill" },
  ] as unknown as Action[]);
  vi.stubGlobal("fetch", async () => new Response("{}", { status: 500, headers: { "Content-Type": "application/json" } }));

  await expect(confirmAiSkill(client, "lib")).rejects.toThrow();
  await expect(confirmAiSkill(client, "own")).resolves.toBeUndefined(); // other actions don't ask
});
