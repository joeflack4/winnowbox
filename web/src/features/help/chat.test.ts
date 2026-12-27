import { QueryClient } from "@tanstack/react-query";
import { http, HttpResponse } from "msw";
import { expect, it, vi } from "vitest";
import { sessionQuery } from "@/api/hooks";
import { queryKeys } from "@/api/keys";
import type * as DeviceCache from "@/cache/device-cache";
import { server } from "@/mocks/server";

const CHAT = "multipaas-help:/api/help";

// The robot of the person before can save its chat while their mail is still being erased.
vi.mock("@/cache/device-cache", async (original) => ({
  ...(await original<typeof DeviceCache>()),
  eraseSavedMail: async () => window.sessionStorage.setItem("multipaas-help:/api/help", "the old chat"),
}));

it("leaves no chat behind when somebody else turns out to be signed in", async () => {
  const user = (email: string) => ({ csrf_token: "t", user: { email } });
  const client = new QueryClient();
  client.setQueryData(queryKeys.session, user("before@example.com"));
  server.use(http.get("/api/session", () => HttpResponse.json(user("after@example.com"))));
  await client.fetchQuery({ ...sessionQuery(client), staleTime: 0 });
  expect(window.sessionStorage.getItem(CHAT)).toBeNull();
});
