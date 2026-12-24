import { useQueryClient } from "@tanstack/react-query";
import { Navigate, useNavigate } from "react-router-dom";
import { ApiError } from "@/api/client";
import { useSession } from "@/api/hooks";
import { Button } from "@/components/ui/button";
import { AuthFrame } from "./AuthFrame";
import { PasswordForm } from "./PasswordForm";
import { signOut } from "./signOut";

/** Where a person with a temporary password lands, whatever page they asked for. */
export function NewPasswordPage() {
  const session = useSession();
  const client = useQueryClient();
  const navigate = useNavigate();
  if (session.error instanceof ApiError && session.error.status === 401) return <Navigate to="/login" replace />;
  if (!session.data) return null;
  if (!session.data.user.must_change_password) return <Navigate to="/" replace />;
  return (
    <AuthFrame intro="Your password is a temporary one.">
      <div className="rounded-2xl border border-border bg-surface p-5 shadow-pop">
        <h2 className="mb-3 font-serif text-lg font-semibold">Choose a new password</h2>
        <PasswordForm />
      </div>
      <p className="mt-4 text-center">
        <Button variant="ghost" size="sm" onClick={() => void signOut(client).then(() => navigate("/login", { replace: true }))}>
          Sign out
        </Button>
      </p>
    </AuthFrame>
  );
}
