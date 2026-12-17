import { X } from "lucide-react";
import { useId, useState, type FormEvent } from "react";
import { Button } from "@/components/ui/button";
import { Input } from "@/components/ui/input";
import { errorMessage } from "@/api/mutations";

export interface StringListEditorProps {
  /** The saved values. */
  values: readonly string[];
  /** Save the whole new list. Reject on failure. */
  save: (next: string[]) => Promise<void>;
  /** Names the list, for example "Prefixes". */
  label: string;
  /** What one value is called, for example "prefix". */
  noun: string;
  placeholder: string;
  emptyText: string;
}

/** A list of short texts with Add and Remove. The list shown is always the one the server saved. */
export function StringListEditor({ values, save, label, noun, placeholder, emptyText }: StringListEditorProps) {
  const [draft, setDraft] = useState("");
  const [problem, setProblem] = useState<string | null>(null);
  const [saving, setSaving] = useState(false);
  const inputId = useId();
  const problemId = useId();

  const run = async (next: string[]): Promise<boolean> => {
    setSaving(true);
    try {
      await save(next);
      return true;
    } catch (caught) {
      setProblem(errorMessage(caught));
      return false;
    } finally {
      setSaving(false);
    }
  };

  const add = async (event: FormEvent) => {
    event.preventDefault();
    const value = draft.trim();
    if (!value) return setProblem(`Type a ${noun} first.`);
    if (value.length > 100) return setProblem("Use 100 characters or fewer.");
    if (values.some((existing) => existing.toLowerCase() === value.toLowerCase())) return setProblem(`That ${noun} is already in the list.`);
    setProblem(null);
    if (await run([...values, value])) setDraft("");
  };

  return (
    <div>
      <h3 className="mb-1.5 text-sm font-medium text-text">{label}</h3>
      {values.length === 0 ? (
        <p className="mb-2 text-sm text-muted">{emptyText}</p>
      ) : (
        <ul aria-label={label} className="mb-2 flex flex-wrap gap-1.5">
          {values.map((value) => (
            <li key={value} className="inline-flex items-center gap-1 rounded-lg border border-border bg-surface-2 py-0.5 pr-0.5 pl-2.5 text-sm">
              <span className="font-mono text-xs">{value}</span>
              <button
                type="button"
                aria-label={`Remove ${value}`}
                disabled={saving}
                onClick={() => {
                  setProblem(null);
                  void run(values.filter((other) => other !== value));
                }}
                className="inline-flex size-6 items-center justify-center rounded-md text-muted hover:bg-surface-3 hover:text-text focus-visible:ring-2 focus-visible:ring-accent/60 focus-visible:outline-none disabled:opacity-50"
              >
                <X aria-hidden className="size-3.5" />
              </button>
            </li>
          ))}
        </ul>
      )}
      <form onSubmit={(event) => void add(event)} className="flex gap-2">
        <label htmlFor={inputId} className="sr-only">
          New {noun}
        </label>
        <Input
          id={inputId}
          value={draft}
          placeholder={placeholder}
          onChange={(event) => setDraft(event.target.value)}
          aria-invalid={problem ? true : undefined}
          aria-describedby={problem ? problemId : undefined}
          className="max-w-xs"
        />
        <Button type="submit" loading={saving}>
          Add {noun}
        </Button>
      </form>
      {problem ? (
        <p id={problemId} role="alert" className="mt-1.5 text-sm text-danger">
          {problem}
        </p>
      ) : null}
    </div>
  );
}
