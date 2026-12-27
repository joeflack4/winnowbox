import { ApiError } from "@/api/client";

export const PERMISSIONS_URL = "https://myaccount.google.com/permissions";

/** One plain sentence for each way connecting can fail. */
export function connectError(error: unknown): string {
  if (!(error instanceof ApiError)) return "Something went wrong, and Gmail isn't connected.";
  switch (error.code) {
    case "gmail_connect_refused":
      return "You didn't allow Winnowbox at Google, so Gmail isn't connected.";
    case "gmail_connect_expired":
      return "That try took too long or was already used, so Gmail isn't connected.";
    case "gmail_permission_missing":
      return "The Gmail permission wasn't ticked at Google. Winnowbox needs it to read and sort your mail.";
    case "gmail_in_use":
      return "That Gmail is already connected to another Winnowbox account.";
    case "gmail_unavailable":
      return "Google couldn't be reached, so Gmail isn't connected.";
    default:
      return error.message;
  }
}
