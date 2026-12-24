import { useQueryClient } from "@tanstack/react-query";
import { LockKeyhole } from "lucide-react";
import { useEffect, useId, useRef, useState, type FormEvent } from "react";
import { Navigate, useLocation, useNavigate } from "react-router-dom";
import { api, ApiError, request } from "@/api/client";
import { useSession } from "@/api/hooks";
import { Button } from "@/components/ui/button";
import { Input } from "@/components/ui/input";
import { queryKeys } from "@/api/keys";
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
  const [email, setEmail] = useState("");
  const [password, setPassword] = useState("");
  const [error, setError] = useState<string | null>(() =>
    new URLSearchParams(window.location.search).get("error") === "google" ? "Signing in with Google didn't work. Try again, or use your email and password." : null,
  );
  const [google, setGoogle] = useState(false);
  const [busy, setBusy] = useState(false);
  const inputRef = useRef<HTMLInputElement>(null);
  const emailId = useId();
  const inputId = useId();
  const errorId = useId();

  useEffect(() => inputRef.current?.focus(), []);
  useEffect(() => void api.get<{ google_sign_in: boolean }>("/api/public-config").then((config) => setGoogle(config.google_sign_in), () => undefined), []);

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
    <main className="grid min-h-screen place-items-center px-4">
      <div className="animate-rise w-full max-w-sm">
        <div className="mb-6 flex flex-col items-center text-center">
          <svg aria-hidden viewBox="0 0 24 24" className="mb-3 size-10">
            <path d="M12 2.5c3.6 3.2 5.4 6.4 5.4 9.6a5.4 5.4 0 0 1-10.8 0c0-3.2 1.8-6.4 5.4-9.6Z" className="fill-accent" />
            <path d="M12 7v13.5" className="stroke-bg" strokeWidth="1.4" strokeLinecap="round" />
            <path d="M12 11.5 9.4 9.6M12 14.8l-3-2.2M12 11.5l2.6-1.9M12 14.8l3-2.2" className="stroke-bg" strokeWidth="1.2" strokeLinecap="round" fill="none" />
          </svg>
          <h1 className="font-serif text-3xl font-semibold tracking-tight">Winnowbox</h1>
          <p className="mt-1 text-sm text-muted">Sort the wheat from the chaff.</p>
        </div>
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
          {google ? (
            <a href="/api/auth/google/start" className="block text-center text-sm font-medium text-accent hover:underline">
              Continue with Google
            </a>
          ) : null}
        </form>
      </div>
    </main>
  );
}
