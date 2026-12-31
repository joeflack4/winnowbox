import type { QueryClient } from "@tanstack/react-query";
import { request, setCsrfToken } from "@/api/client";
import { eraseSavedMail } from "@/cache/device-cache";
import { forgetHelpChat } from "@/features/help/chat";
import { forgetAnswers } from "@/features/skills/held";
import { resetDrafts } from "@/features/thread/drafts";

/** End the session and forget everything this person's pages had loaded. */
export async function signOut(client: QueryClient): Promise<void> {
  try {
    await request("POST", "/api/logout", { idempotent: false });
  } catch {
    // Signing out locally is still right if the server is unreachable.
  }
  forgetSession(client);
}

/** Forget everything this person's pages had loaded, and erase the mail saved in this browser, once the server has ended the session. */
export function forgetSession(client: QueryClient): void {
  setCsrfToken(null);
  resetDrafts();
  forgetHelpChat();
  forgetAnswers();
  client.clear();
  void eraseSavedMail();
}
