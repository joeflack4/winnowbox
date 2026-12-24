import { Eye, EyeOff } from "lucide-react";
import { useId, useState } from "react";
import { IconButton } from "@/components/ui/icon-button";
import { Input } from "@/components/ui/input";
import { PASSWORD_MAX } from "./words";

export interface PasswordFieldProps {
  label: string;
  value: string;
  onChange: (value: string) => void;
  autoComplete: "new-password" | "current-password";
  hint?: string;
  error?: string | null;
}

/** A labelled password box with a button that shows what was typed. */
export function PasswordField({ label, value, onChange, autoComplete, hint, error }: PasswordFieldProps) {
  const [shown, setShown] = useState(false);
  const id = useId();
  const note = useId();
  return (
    <div className="space-y-1.5">
      <label htmlFor={id} className="text-sm font-medium text-text">
        {label}
      </label>
      <div className="flex items-center gap-1.5">
        <Input
          id={id}
          type={shown ? "text" : "password"}
          autoComplete={autoComplete}
          maxLength={PASSWORD_MAX}
          value={value}
          onChange={(event) => onChange(event.target.value)}
          aria-invalid={error ? true : undefined}
          aria-describedby={error || hint ? note : undefined}
          className="min-w-0 flex-1"
        />
        <IconButton icon={shown ? EyeOff : Eye} label={shown ? `Hide ${label.toLowerCase()}` : `Show ${label.toLowerCase()}`} aria-pressed={shown} onClick={() => setShown(!shown)} />
      </div>
      {error ? (
        <p id={note} role="alert" className="text-sm text-danger">
          {error}
        </p>
      ) : hint ? (
        <p id={note} className="text-xs text-muted">
          {hint}
        </p>
      ) : null}
    </div>
  );
}
