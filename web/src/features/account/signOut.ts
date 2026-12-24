import type { QueryClient } from "@tanstack/react-query";
import { request, setCsrfToken } from "@/api/client";
import { resetDrafts } from "@/features/thread/drafts";

/** End the session and forget everything this person's pages had loaded. */
export async function signOut(client: QueryClient): Promise<void> {
  try {
    await request("POST", "/api/logout", { idempotent: false });
  } catch {
    // Signing out locally is still right if the server is unreachable.
  }
  setCsrfToken(null);
  resetDrafts();
  client.clear();
}
