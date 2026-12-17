import { X } from "lucide-react";
import { useId, useImperativeHandle, useRef, useState, type ClipboardEvent, type KeyboardEvent, type Ref } from "react";
import { cn } from "@/lib/cn";
import { MAX_RECIPIENTS, parseAddresses } from "./recipients";

/** What the parent can do with a field: focus it, or commit whatever is typed and read the result. */
export interface RecipientFieldHandle {
  focus: () => void;
  /** Turn the typed text into chips now. `values` is the list after that; `ok` is false when text was refused. */
  flush: () => { values: string[]; ok: boolean };
}

export interface RecipientFieldProps {
  /** "To" or "Cc". Also the field's accessible name. */
  label: string;
  values: readonly string[];
  onChange: (values: string[]) => void;
  /** A message from the parent, for example "Add at least one recipient." */
  error?: string | null;
  disabled?: boolean;
  ref?: Ref<RecipientFieldHandle>;
}

const quote = (text: string) => `“${text}”`;

/**
 * Recipients as removable chips (guide 9.3). Enter, comma, semicolon, Tab or leaving the field
 * adds what was typed; pasting several addresses adds them all; Backspace in the empty box removes
 * the last chip. Bad entries stay in the box with a message instead of being dropped.
 */
export function RecipientField({ label, values, onChange, error, disabled, ref }: RecipientFieldProps) {
  const inputRef = useRef<HTMLInputElement>(null);
  const [text, setText] = useState("");
  const [note, setNote] = useState<string | null>(null);
  const inputId = useId();
  const messageId = useId();

  /** Add the addresses found in `raw`. Returns the new list, and what is left over in the box. */
  const commit = (raw: string): { values: string[]; leftover: string; ok: boolean } => {
    const { valid, invalid } = parseAddresses(raw);
    const known = new Set(values.map((value) => value.toLowerCase()));
    const fresh = valid.filter((address) => !known.has(address.toLowerCase()));
    const room = Math.max(0, MAX_RECIPIENTS - values.length);
    const added = fresh.slice(0, room);
    const problems: string[] = [];
    if (invalid.length > 0) {
      problems.push(
        invalid.length === 1
          ? `${quote(invalid[0] ?? "")} isn't a valid email address.`
          : `${invalid.map(quote).join(", ")} aren't valid email addresses.`,
      );
    }
    if (fresh.length > room) problems.push(`At most ${MAX_RECIPIENTS} addresses in ${label}.`);
    else if (valid.length > fresh.length && added.length === 0 && invalid.length === 0) problems.push("Already added.");
    setNote(problems.length > 0 ? problems.join(" ") : null);
    const next = added.length > 0 ? [...values, ...added] : [...values];
    if (added.length > 0) onChange(next);
    return { values: next, leftover: invalid.join(", "), ok: invalid.length === 0 && fresh.length <= room };
  };

  const commitTyped = () => {
    if (!text.trim()) return { values: [...values], ok: true };
    const result = commit(text);
    setText(result.leftover);
    return result;
  };

  useImperativeHandle(ref, () => ({
    focus: () => inputRef.current?.focus(),
    flush: () => {
      const { values: next, ok } = commitTyped();
      return { values: next, ok };
    },
  }));

  const remove = (index: number) => {
    const gone = values[index];
    onChange(values.filter((_, position) => position !== index));
    setNote(gone ? `Removed ${gone}.` : null);
    inputRef.current?.focus();
  };

  const onKeyDown = (event: KeyboardEvent<HTMLInputElement>) => {
    if (event.key === "Enter" || event.key === "," || event.key === ";") {
      if (text.trim()) {
        event.preventDefault();
        commitTyped();
      } else if (event.key !== "Enter") event.preventDefault();
    } else if (event.key === "Tab") {
      if (text.trim()) commitTyped();
    } else if (event.key === "Backspace" && text === "" && values.length > 0) {
      event.preventDefault();
      remove(values.length - 1);
    }
  };

  const onPaste = (event: ClipboardEvent<HTMLInputElement>) => {
    const pasted = event.clipboardData.getData("text");
    if (!/[\s,;<>]/.test(pasted.trim())) return;
    event.preventDefault();
    const result = commit(pasted);
    setText((current) => [current.trim(), result.leftover].filter(Boolean).join(", "));
  };

  const message = error ?? note;
  const isError = Boolean(error) || (note !== null && !note.startsWith("Removed"));
  return (
    <div className="flex flex-wrap items-start gap-x-2 gap-y-1 sm:flex-nowrap">
      <label htmlFor={inputId} className="w-7 shrink-0 pt-1.5 text-xs font-medium text-muted">
        {label}
      </label>
      <div className="min-w-0 flex-1">
        <div
          className={cn(
            "flex min-h-9 flex-wrap items-center gap-1 rounded-lg border border-border-strong bg-surface px-1.5 py-1 focus-within:border-accent focus-within:ring-2 focus-within:ring-accent/40",
            isError && "border-danger/60",
            disabled && "opacity-50",
          )}
        >
          {values.map((address, index) => (
            <span
              key={address}
              className="inline-flex max-w-full items-center gap-1 rounded-md bg-surface-3 py-0.5 pr-0.5 pl-2 text-xs text-text"
            >
              <span className="truncate">{address}</span>
              <button
                type="button"
                disabled={disabled}
                aria-label={`Remove ${address} from ${label}`}
                onClick={() => remove(index)}
                className="rounded p-0.5 text-muted hover:bg-border-strong hover:text-text"
              >
                <X aria-hidden className="size-3" />
              </button>
            </span>
          ))}
          <input
            ref={inputRef}
            id={inputId}
            type="text"
            inputMode="email"
            autoComplete="off"
            autoCapitalize="off"
            spellCheck={false}
            disabled={disabled}
            value={text}
            placeholder={values.length === 0 ? "name@example.com" : ""}
            aria-invalid={isError || undefined}
            aria-describedby={message ? messageId : undefined}
            onChange={(event) => {
              setText(event.target.value);
              if (note) setNote(null);
            }}
            onKeyDown={onKeyDown}
            onPaste={onPaste}
            onBlur={() => {
              if (text.trim()) commitTyped();
            }}
            className="h-7 min-w-32 flex-1 bg-transparent px-1 text-sm text-text outline-none placeholder:text-muted/60"
          />
        </div>
        <p id={messageId} role={isError ? "alert" : "status"} className={cn("mt-1 text-xs", isError ? "text-danger" : "text-muted", !message && "sr-only")}>
          {message}
        </p>
      </div>
    </div>
  );
}
