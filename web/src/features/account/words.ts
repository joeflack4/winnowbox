import type { Feature } from "@/api/models";
import { ApiError } from "@/api/client";

export const PASSWORD_MIN = 10;
export const PASSWORD_MAX = 200;

/** The two parts of the app, as a person chooses them at sign-up and in Settings. */
export const FEATURE_CHOICES: readonly { key: Feature; name: string; about: string }[] = [
  { key: "inbox", name: "Everyday inbox", about: "Your inbox in sections by label, with quick actions on every email." },
  { key: "fresh_start", name: "Fresh Start", about: "Suggests labels for a big pile of unsorted email, and you approve them." },
];

export const PRIVACY_URL = "https://github.com/joeflack4/winnowbox/blob/main/docs/PRIVACY.md";
export const TERMS_URL = "https://github.com/joeflack4/winnowbox/blob/main/docs/TERMS.md";

/** Where the Plans page lives in `app/router.tsx`; null hides the links to it. */
export const PLANS_PATH: string | null = "/plans";

/** Words for a failed sign-up or password change. */
export function accountError(error: unknown): string {
  if (!(error instanceof ApiError)) return "Something went wrong. Try again.";
  switch (error.code) {
    case "invalid_credentials":
      return "Your current password isn't right.";
    case "email_taken":
      return "There is already an account with that email. Sign in instead.";
    case "signups_closed":
      return "Sign-ups are closed right now.";
    case "rate_limited": {
      const minutes = error.retryAfter ? Math.max(1, Math.ceil(error.retryAfter / 60)) : null;
      return minutes ? `Too many tries. Wait about ${minutes} ${minutes === 1 ? "minute" : "minutes"} and try again.` : "Too many tries. Wait a little and try again.";
    }
    default:
      return error.message;
  }
}
