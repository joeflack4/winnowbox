import { useQueryClient } from "@tanstack/react-query";
import { useId, useState, type FormEvent } from "react";
import { Link, Navigate, useNavigate } from "react-router-dom";
import { request } from "@/api/client";
import { usePublicConfig, useSession } from "@/api/hooks";
import { queryKeys } from "@/api/keys";
import type { Feature } from "@/api/models";
import { Button } from "@/components/ui/button";
import { Checkbox } from "@/components/ui/checkbox";
import { Input } from "@/components/ui/input";
import { cn } from "@/lib/cn";
import { AuthFrame } from "./AuthFrame";
import { GoogleLink } from "./GoogleLink";
import { PasswordField } from "./PasswordField";
import { Turnstile } from "./Turnstile";
import { accountError, FEATURE_CHOICES, PASSWORD_MIN, PRIVACY_URL, TERMS_URL } from "./words";

const link = "font-medium text-accent underline underline-offset-2 hover:text-accent-strong";

/** Make an account: email, password and which parts of the app to use. */
export function SignupPage() {
  const client = useQueryClient();
  const navigate = useNavigate();
  const session = useSession();
  const config = usePublicConfig();
  const [email, setEmail] = useState("");
  const [password, setPassword] = useState("");
  const [features, setFeatures] = useState<readonly Feature[]>([]);
  const [error, setError] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);
  const [botToken, setBotToken] = useState<string | null>(null);
  const [botTry, setBotTry] = useState(0);
  const emailId = useId();
  const siteKey = config.data?.turnstile_site_key ?? null;

  if (session.data) return <Navigate to="/" replace />;

  const short = password.length < PASSWORD_MIN;
  const ready = email.trim() !== "" && !short && features.length > 0 && !config.isPending && (!siteKey || botToken !== null);

  const toggle = (key: Feature, on: boolean) => setFeatures((all) => FEATURE_CHOICES.map((c) => c.key).filter((k) => (k === key ? on : all.includes(k))));

  const submit = async (event: FormEvent) => {
    event.preventDefault();
    if (busy || !ready) return;
    setBusy(true);
    setError(null);
    try {
      await request("POST", "/api/signup", { body: { email: email.trim(), password, features, ...(siteKey ? { turnstile_token: botToken } : {}) }, idempotent: false });
      client.removeQueries({ predicate: (query) => query.queryKey[0] !== queryKeys.session[0] });
      await client.invalidateQueries({ queryKey: queryKeys.session });
      navigate("/", { replace: true });
    } catch (caught) {
      setError(accountError(caught));
      setBusy(false);
      setBotToken(null); // a token works once
      setBotTry((n) => n + 1);
    }
  };

  if (config.data && !config.data.signups_open) {
    return (
      <AuthFrame>
        <p className="text-center text-sm text-muted">
          Sign-ups are closed right now.{" "}
          <Link to="/login" className={link}>
            Sign in
          </Link>
        </p>
      </AuthFrame>
    );
  }

  return (
    <AuthFrame intro="Create your account.">
      <form onSubmit={(event) => void submit(event)} className="space-y-4 rounded-2xl border border-border bg-surface p-5 shadow-pop">
        <div className="space-y-1.5">
          <label htmlFor={emailId} className="text-sm font-medium text-text">
            Email
          </label>
          <Input id={emailId} type="email" autoComplete="username" value={email} onChange={(event) => setEmail(event.target.value)} />
        </div>
        <PasswordField label="Password" autoComplete="new-password" value={password} onChange={setPassword} hint={`At least ${PASSWORD_MIN} characters.`} />

        <fieldset className="space-y-2">
          <legend className="mb-2 text-sm font-medium text-text">What would you like to use? Choose one or both.</legend>
          {FEATURE_CHOICES.map((choice) => {
            const on = features.includes(choice.key);
            return (
              <label key={choice.key} htmlFor={`${emailId}-${choice.key}-box`} className={cn("flex cursor-pointer items-start gap-3 rounded-xl border p-3 transition-colors", on ? "border-accent bg-accent/[0.07]" : "border-border-strong hover:border-muted")}>
                <Checkbox id={`${emailId}-${choice.key}-box`} checked={on} onChange={(event) => toggle(choice.key, event.target.checked)} aria-label={choice.name} aria-describedby={`${emailId}-${choice.key}`} className="mt-0.5" />
                <span className="min-w-0">
                  <span className="block text-sm font-medium text-text">{choice.name}</span>
                  <span id={`${emailId}-${choice.key}`} className="block text-xs text-muted">
                    {choice.about}
                  </span>
                </span>
              </label>
            );
          })}
        </fieldset>

        <p className="text-xs text-muted">
          New accounts work on a sample mailbox of made-up emails, because connecting Gmail isn&rsquo;t possible yet. Read the{" "}
          <a href={PRIVACY_URL} target="_blank" rel="noopener noreferrer" className={link}>
            privacy policy
          </a>{" "}
          and{" "}
          <a href={TERMS_URL} target="_blank" rel="noopener noreferrer" className={link}>
            terms
          </a>
          , which are still drafts.
        </p>

        {siteKey ? <Turnstile key={botTry} siteKey={siteKey} onToken={setBotToken} /> : null}

        {error ? (
          <p role="alert" className="text-sm text-danger">
            {error}
          </p>
        ) : null}
        <Button type="submit" variant="primary" className="w-full" loading={busy} disabled={!ready}>
          Create account
        </Button>
        {config.data?.google_sign_in ? <GoogleLink /> : null}
      </form>
      <p className="mt-4 text-center text-sm text-muted">
        Already have an account?{" "}
        <Link to="/login" className={link}>
          Sign in
        </Link>
      </p>
    </AuthFrame>
  );
}
