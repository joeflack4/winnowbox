import { useQueryClient } from "@tanstack/react-query";
import { useState, type FormEvent } from "react";
import { request } from "@/api/client";
import { queryKeys } from "@/api/keys";
import { Button } from "@/components/ui/button";
import { PasswordField } from "./PasswordField";
import { accountError, PASSWORD_MIN } from "./words";

/** Change the password. Signs out every other device; this one gets a new session. */
export function PasswordForm({ onDone }: { onDone?: () => void }) {
  const client = useQueryClient();
  const [current, setCurrent] = useState("");
  const [next, setNext] = useState("");
  const [error, setError] = useState<string | null>(null);
  const [saved, setSaved] = useState(false);
  const [busy, setBusy] = useState(false);
  const ready = current !== "" && next.length >= PASSWORD_MIN;

  const submit = async (event: FormEvent) => {
    event.preventDefault();
    if (busy || !ready) return;
    setBusy(true);
    setError(null);
    setSaved(false);
    try {
      await request("POST", "/api/account/password", { body: { current_password: current, new_password: next }, idempotent: false });
      setCurrent("");
      setNext("");
      setSaved(true);
      // The new session has a new token; read it before anything else is changed.
      await client.invalidateQueries({ queryKey: queryKeys.session });
      onDone?.();
    } catch (caught) {
      setError(accountError(caught));
    } finally {
      setBusy(false);
    }
  };

  return (
    <form onSubmit={(event) => void submit(event)} aria-label="Change password" className="space-y-3">
      <PasswordField label="Current password" autoComplete="current-password" value={current} onChange={setCurrent} />
      <PasswordField label="New password" autoComplete="new-password" value={next} onChange={setNext} hint={`At least ${PASSWORD_MIN} characters.`} />
      {error ? (
        <p role="alert" className="text-sm text-danger">
          {error}
        </p>
      ) : null}
      {saved ? (
        <p role="status" className="text-sm text-ok">
          Password changed. Other devices were signed out.
        </p>
      ) : null}
      <Button type="submit" variant="primary" loading={busy} disabled={!ready}>
        Save new password
      </Button>
    </form>
  );
}
