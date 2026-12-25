import { useQueryClient } from "@tanstack/react-query";
import { useId, useState, type FormEvent } from "react";
import { useNavigate } from "react-router-dom";
import { ApiError, request } from "@/api/client";
import type { AccountUser } from "@/api/models";
import { Button, buttonVariants } from "@/components/ui/button";
import { Dialog } from "@/components/ui/dialog";
import { Input } from "@/components/ui/input";
import { PasswordField } from "./PasswordField";
import { forgetSession } from "./signOut";
import { accountError, PRIVACY_URL, TERMS_URL } from "./words";

const link = "font-medium text-accent underline underline-offset-2 hover:text-accent-strong";

/** A copy of one's data and, for everyone but the owner, deleting the account. */
export function YourData({ user }: { user: AccountUser }) {
  const [deleting, setDeleting] = useState(false);
  return (
    <div>
      <h3 className="mb-2 text-sm font-medium text-text">Your data</h3>
      <p className="mb-2 text-xs text-muted">
        Export a file with what Winnowbox stores about your account. Passwords and keys are never in it. Read the drafts of the{" "}
        <a href={PRIVACY_URL} target="_blank" rel="noopener noreferrer" className={link}>
          privacy policy
        </a>{" "}
        and{" "}
        <a href={TERMS_URL} target="_blank" rel="noopener noreferrer" className={link}>
          terms
        </a>
        .
      </p>
      <div className="flex flex-wrap gap-2">
        <a href="/api/account/export" download="winnowbox-data.json" className={buttonVariants()}>
          Export my data
        </a>
        {user.is_owner ? null : (
          <Button variant="danger" onClick={() => setDeleting(true)}>
            Delete my account
          </Button>
        )}
      </div>
      {user.is_owner ? null : (
        <Dialog
          open={deleting}
          onOpenChange={setDeleting}
          title="Delete your account?"
          description="This deletes your account and everything Winnowbox stores for it. It cannot be undone."
          className="max-w-sm"
        >
          <DeleteForm user={user} onCancel={() => setDeleting(false)} />
        </Dialog>
      )}
    </div>
  );
}

/** Asks again who this is: the password, or for an account made with Google, the email address typed out. */
function DeleteForm({ user, onCancel }: { user: AccountUser; onCancel: () => void }) {
  const client = useQueryClient();
  const navigate = useNavigate();
  const emailId = useId();
  const [typed, setTyped] = useState("");
  const [error, setError] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);
  const ready = user.has_password ? typed !== "" : typed.trim().toLowerCase() === user.email;

  const submit = async (event: FormEvent) => {
    event.preventDefault();
    if (busy || !ready) return;
    setBusy(true);
    setError(null);
    try {
      const body = user.has_password ? { password: typed } : { confirm_email: typed.trim() };
      await request("POST", "/api/account/delete", { body, idempotent: false });
      forgetSession(client);
      navigate("/login?deleted=1", { replace: true });
    } catch (caught) {
      setError(caught instanceof ApiError && caught.code === "invalid_credentials" ? "That password isn't right." : accountError(caught));
      setBusy(false);
    }
  };

  return (
    <form onSubmit={(event) => void submit(event)} aria-label="Delete account" className="space-y-4">
      {user.has_password ? (
        <PasswordField label="Your password" autoComplete="current-password" value={typed} onChange={setTyped} />
      ) : (
        <div className="space-y-1.5">
          <label htmlFor={emailId} className="text-sm font-medium text-text">
            Type {user.email} to confirm
          </label>
          <Input id={emailId} type="email" autoComplete="off" value={typed} onChange={(event) => setTyped(event.target.value)} />
        </div>
      )}
      {error ? (
        <p role="alert" className="text-sm text-danger">
          {error}
        </p>
      ) : null}
      <div className="flex justify-end gap-2">
        <Button variant="ghost" onClick={onCancel}>
          Cancel
        </Button>
        <Button type="submit" variant="danger" loading={busy} disabled={!ready}>
          Delete for good
        </Button>
      </div>
    </form>
  );
}
