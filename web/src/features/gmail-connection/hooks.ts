import { useQuery } from "@tanstack/react-query";
import { api } from "@/api/client";
import { queryKeys } from "@/api/keys";
import type { GmailConnection } from "@/api/models";
import { useApiMutation } from "@/api/mutations";
import { eraseSavedMail } from "@/cache/device-cache";
import { resetDrafts } from "@/features/thread/drafts";
import { browser } from "./browser";

export function useGmailConnection(enabled = true) {
  return useQuery({ queryKey: queryKeys.gmailConnection, queryFn: () => api.get<GmailConnection>("/api/gmail/connection"), enabled });
}

/** Off to Google, where the person chooses the account and allows it. */
export function useConnectGmail() {
  return useApiMutation<void, { url: string }>({
    send: () => api.post("/api/gmail/connection/start", undefined, { idempotent: false }),
    onSuccess: ({ url }) => browser.assign(url),
    errorTitle: "Couldn't start connecting Gmail",
  });
}

/** The mailbox just changed: nothing saved or written for the old one may be shown with the new one. */
export async function forgetMail(): Promise<void> {
  resetDrafts();
  await eraseSavedMail();
}
