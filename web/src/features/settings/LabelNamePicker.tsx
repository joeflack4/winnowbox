import { ChevronDown, X } from "lucide-react";
import { useState } from "react";
import { useLabels } from "@/api/hooks";
import { errorMessage } from "@/api/mutations";
import { Button } from "@/components/ui/button";
import { Menu, MenuCheckItem, MenuContent, MenuTrigger } from "@/components/ui/menu";

/** How many chosen names show before "Show all". */
export const VISIBLE_NAMES = 5;

export interface LabelNamePickerProps {
  /** The saved names. */
  values: readonly string[];
  /** Save the whole new list. Reject on failure. */
  save: (next: string[]) => Promise<void>;
}

/**
 * The "Names" list of labels that are not groups: a drop-down multi-select of labels that already exist, with the
 * chosen ones shown as chips (the first five, then "Show all"). Free text is not allowed here. A saved name whose
 * label is gone still shows, so it can be removed.
 */
export function LabelNamePicker({ values, save }: LabelNamePickerProps) {
  const labels = useLabels();
  const [expanded, setExpanded] = useState(false);
  const [problem, setProblem] = useState<string | null>(null);
  const [saving, setSaving] = useState(false);

  const options = (labels.data ?? []).filter((label) => !label.is_ai).map((label) => label.name);
  const chosen = new Set(values.map((value) => value.toLowerCase()));

  const run = async (next: string[]) => {
    setSaving(true);
    setProblem(null);
    try {
      await save(next);
    } catch (caught) {
      setProblem(errorMessage(caught));
    } finally {
      setSaving(false);
    }
  };

  const toggle = (name: string) =>
    void run(chosen.has(name.toLowerCase()) ? values.filter((value) => value.toLowerCase() !== name.toLowerCase()) : [...values, name]);

  const shown = expanded ? values : values.slice(0, VISIBLE_NAMES);
  const hidden = values.length - VISIBLE_NAMES;

  return (
    <div>
      <h3 className="mb-1.5 text-sm font-medium text-text">Names</h3>
      {values.length === 0 ? (
        <p className="mb-2 text-sm text-muted">No names.</p>
      ) : (
        <ul aria-label="Names" className="mb-2 flex flex-wrap gap-1.5">
          {shown.map((value) => (
            <li key={value} className="inline-flex items-center gap-1 rounded-lg border border-border bg-surface-2 py-0.5 pr-0.5 pl-2.5 text-sm">
              <span className="font-mono text-xs">{value}</span>
              <button
                type="button"
                aria-label={`Remove ${value}`}
                disabled={saving}
                onClick={() => toggle(value)}
                className="inline-flex size-6 items-center justify-center rounded-md text-muted hover:bg-surface-3 hover:text-text focus-visible:ring-2 focus-visible:ring-accent/60 focus-visible:outline-none disabled:opacity-50"
              >
                <X aria-hidden className="size-3.5" />
              </button>
            </li>
          ))}
        </ul>
      )}
      {hidden > 0 ? (
        <Button size="sm" variant="ghost" className="mb-2" aria-expanded={expanded} onClick={() => setExpanded(!expanded)}>
          {expanded ? "Show fewer" : `Show all (${values.length})`}
        </Button>
      ) : null}
      <div>
        <Menu>
          <MenuTrigger asChild>
            <Button loading={labels.isPending} disabled={saving} aria-label="Choose names">
              Choose labels
              <ChevronDown aria-hidden className="size-4" />
            </Button>
          </MenuTrigger>
          <MenuContent className="max-h-72 overflow-y-auto">
            {options.length === 0 ? (
              <p className="px-2.5 py-1.5 text-sm text-muted">No labels yet.</p>
            ) : (
              options.map((name) => (
                <MenuCheckItem key={name} checked={chosen.has(name.toLowerCase())} keepOpen onSelect={() => toggle(name)}>
                  <span className="font-mono text-xs">{name}</span>
                </MenuCheckItem>
              ))
            )}
          </MenuContent>
        </Menu>
      </div>
      {problem ? (
        <p role="alert" className="mt-1.5 text-sm text-danger">
          {problem}
        </p>
      ) : null}
    </div>
  );
}
