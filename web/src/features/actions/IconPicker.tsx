import { useId, useState } from "react";
import { ICON_CHOICES } from "@/components/ui/action-icons";
import { ActionIcon } from "./ActionIcon";
import { Input } from "@/components/ui/input";
import { cn } from "@/lib/cn";

export interface IconPickerProps {
  value: string;
  onChange: (name: string) => void;
}

/** Pick an icon from the bundled set. The search box narrows the grid by name. */
export function IconPicker({ value, onChange }: IconPickerProps) {
  const [query, setQuery] = useState("");
  const searchId = useId();
  const needle = query.trim().toLowerCase();
  const shown = ICON_CHOICES.filter((choice) => !needle || choice.label.toLowerCase().includes(needle) || choice.name.includes(needle));
  const current = ICON_CHOICES.find((choice) => choice.name === value);

  return (
    <div className="space-y-2">
      <div className="flex items-center gap-2 text-sm">
        <ActionIcon action={{ icon: value, key: null }} className="size-4 text-accent" />
        <span>
          Selected: <strong className="font-medium">{current?.label ?? value}</strong>
          {current ? null : <span className="text-muted"> (not in the picker; pick another to change it)</span>}
        </span>
      </div>
      <label htmlFor={searchId} className="sr-only">
        Search icons
      </label>
      <Input id={searchId} type="search" value={query} onChange={(event) => setQuery(event.target.value)} placeholder="Search icons" />
      {shown.length === 0 ? (
        <p role="status" className="text-sm text-muted">
          No icons match &ldquo;{query}&rdquo;.
        </p>
      ) : (
        <div role="group" aria-label="Icons" className="grid max-h-44 grid-cols-6 gap-1 overflow-y-auto rounded-lg border border-border p-1.5 sm:grid-cols-8">
          {shown.map(({ name, label, icon: Icon }) => (
            <button
              key={name}
              type="button"
              aria-label={label}
              aria-pressed={name === value}
              title={label}
              onClick={() => onChange(name)}
              className={cn(
                "inline-flex size-9 items-center justify-center rounded-lg text-muted hover:bg-surface-3 hover:text-text focus-visible:ring-2 focus-visible:ring-accent/60 focus-visible:outline-none",
                name === value && "bg-accent/15 text-accent ring-1 ring-accent/50",
              )}
            >
              <Icon aria-hidden className="size-[1.0625rem]" strokeWidth={1.75} />
            </button>
          ))}
        </div>
      )}
    </div>
  );
}
