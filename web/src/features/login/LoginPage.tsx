import { useQueryClient } from "@tanstack/react-query";
import { LockKeyhole } from "lucide-react";
import { useEffect, useId, useRef, useState, type FormEvent } from "react";
import { Link, Navigate, useLocation, useNavigate } from "react-router-dom";
import { ApiError, request } from "@/api/client";
import { usePublicConfig, useSession } from "@/api/hooks";
import { Button } from "@/components/ui/button";
import { Input } from "@/components/ui/input";
import { queryKeys } from "@/api/keys";
import { AuthFrame } from "@/features/account/AuthFrame";
import { GoogleLink } from "@/features/account/GoogleLink";
import { safeTarget } from "./safe-target";

function messageFor(error: unknown): string {
  if (error instanceof ApiError) {
    if (error.code === "invalid_credentials") return "That email or password isn't right.";
    if (error.code === "rate_limited") {
      const minutes = error.retryAfter ? Math.max(1, Math.ceil(error.retryAfter / 60)) : null;
      return minutes ? `Too many tries. Wait about ${minutes} ${minutes === 1 ? "minute" : "minutes"} and try again.` : "Too many tries. Wait a little and try again.";
    }
    return error.message;
  }
  return "Something went wrong. Try again.";
}

/** The sign-in page: email and password. */
export function LoginPage() {
  const client = useQueryClient();
  const navigate = useNavigate();
  const location = useLocation();
  const session = useSession();
  const config = usePublicConfig();
  const [email, setEmail] = useState("");
  const [password, setPassword] = useState("");
  const [error, setError] = useState<string | null>(() => {
    const failed = new URLSearchParams(location.search).get("error");
    if (failed === "switched_off") return "This account is switched off.";
    return failed === "google" ? "Signing in with Google didn't work. Try again, or use your email and password." : null;
  });
  const [busy, setBusy] = useState(false);
  const inputRef = useRef<HTMLInputElement>(null);
  const emailId = useId();
  const inputId = useId();
  const errorId = useId();

  useEffect(() => inputRef.current?.focus(), []);

  const target = safeTarget((location.state as { from?: string } | null)?.from);
  if (session.data) return <Navigate to={target} replace />;

  const submit = async (event: FormEvent) => {
    event.preventDefault();
    if (busy || email.trim() === "" || password === "") return;
    setBusy(true);
    setError(null);
    try {
      await request("POST", "/api/login", { body: { email: email.trim(), password }, idempotent: false });
      setPassword("");
      client.removeQueries({ predicate: (query) => query.queryKey[0] !== queryKeys.session[0] });
      await client.invalidateQueries({ queryKey: queryKeys.session });
      navigate(target, { replace: true });
    } catch (caught) {
      setError(messageFor(caught));
      setBusy(false);
    }
  };

  return (
    <AuthFrame>
      {new URLSearchParams(location.search).get("deleted") === "1" ? (
        <p role="status" className="mb-4 text-center text-sm text-ok">
          Your account was deleted.
        </p>
      ) : null}
      <form onSubmit={(event) => void submit(event)} className="space-y-4 rounded-2xl border border-border bg-surface p-5 shadow-pop">
        <div className="space-y-1.5">
          <label htmlFor={emailId} className="text-sm font-medium text-text">
            Email
          </label>
          <Input
            id={emailId}
            type="email"
            autoComplete="username"
            ref={inputRef}
            value={email}
            onChange={(event) => setEmail(event.target.value)}
            aria-invalid={error ? true : undefined}
            aria-describedby={error ? errorId : undefined}
          />
        </div>
        <div className="space-y-1.5">
          <label htmlFor={inputId} className="text-sm font-medium text-text">
            Password
          </label>
          <Input
            id={inputId}
            type="password"
            autoComplete="current-password"
            value={password}
            onChange={(event) => setPassword(event.target.value)}
            aria-invalid={error ? true : undefined}
            aria-describedby={error ? errorId : undefined}
          />
          {error ? (
            <p id={errorId} role="alert" className="text-sm text-danger">
              {error}
            </p>
          ) : null}
        </div>
        <Button type="submit" variant="primary" className="w-full" loading={busy} disabled={email.trim() === "" || password === ""}>
          {busy ? null : <LockKeyhole aria-hidden className="size-4" />}
          Sign in
        </Button>
        {config.data?.google_sign_in ? <GoogleLink /> : null}
      </form>
      {config.data?.signups_open ? (
        <p className="mt-4 text-center text-sm text-muted">
          New here?{" "}
          <Link to="/signup" className="font-medium text-accent underline underline-offset-2 hover:text-accent-strong">
            Create an account
          </Link>
        </p>
      ) : null}
    </AuthFrame>
  );
}
