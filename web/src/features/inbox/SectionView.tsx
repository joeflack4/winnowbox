import { ChevronRight } from "lucide-react";
import { useId, type ReactNode } from "react";
import type { Section } from "@/api/models";
import { Badge } from "@/components/ui/badge";
import { Checkbox } from "@/components/ui/checkbox";
import { cn } from "@/lib/cn";

export interface SectionViewProps {
  section: Section;
  collapsed: boolean;
  onToggle: () => void;
  /** Shown when the section has no threads (only Uncategorized can be empty). */
  emptyText: string;
  /** How many of the section's emails can be ticked, and how many of those are ticked. Drives the select-all box. */
  selectable?: number;
  selected?: number;
  /** Tick all of the section's emails, or untick them all. */
  onSelectAll?: (on: boolean) => void;
  /** The rows, as `<li>` elements. */
  children: ReactNode;
}

/** A collapsible section: a header button with the title and a count, then its rows (guide 9.1). */
export function SectionView({ section, collapsed, onToggle, emptyText, selectable = 0, selected = 0, onSelectAll, children }: SectionViewProps) {
  const headingId = useId();
  const listId = useId();
  const count = section.thread_ids.length;
  const isAi = section.kind === "ai";
  return (
    <section
      aria-labelledby={headingId}
      data-testid={`section-${section.key}`}
      className={cn(
        "overflow-hidden rounded-2xl border border-border bg-surface/90 shadow-[0_1px_0_0_rgb(255_255_255/0.02)_inset]",
        isAi && "border-l-2 border-l-ai/60",
      )}
    >
      <div className="flex items-center transition-colors hover:bg-surface-2/70">
      {onSelectAll && selectable > 0 ? (
        <Checkbox
          aria-label={`All emails in ${section.title}`}
          checked={selected === selectable}
          indeterminate={selected > 0 && selected < selectable}
          onChange={() => onSelectAll(selected < selectable)}
          className="ml-3 mr-1"
        />
      ) : null}
      <h2 id={headingId} className="m-0 min-w-0 flex-1">
        <button
          type="button"
          aria-expanded={!collapsed}
          aria-controls={collapsed ? undefined : listId}
          onClick={onToggle}
          className="flex w-full items-center gap-2.5 px-3 py-2.5 text-left"
        >
          <ChevronRight
            aria-hidden
            className={cn("size-4 shrink-0 text-muted transition-transform duration-200", !collapsed && "rotate-90")}
          />
          <span className={cn("font-serif text-[0.9375rem] font-semibold tracking-tight", isAi ? "text-ai" : "text-text")}>
            {section.title}
          </span>
          {isAi ? <Badge tone="ai">AI, unconfirmed</Badge> : null}
          <span className="ml-auto rounded-full bg-surface-3 px-2 py-0.5 text-xs font-medium text-muted tabular-nums" aria-label={`${count} ${count === 1 ? "email" : "emails"}`}>
            {count}
          </span>
        </button>
      </h2>
      </div>
      {collapsed ? null : (
        <div id={listId} className="border-t border-border/70">
          {section.kind === "ignored" ? (
            <p className="border-b border-border/60 px-4 py-2.5 text-sm text-muted">
              Ignored emails stay in your inbox until you archive or delete them. Classify all skips them.
            </p>
          ) : null}
          {count === 0 ? (
            <p className="px-4 py-6 text-center text-sm text-muted">{emptyText}</p>
          ) : (
            <ul className="m-0 list-none p-0">{children}</ul>
          )}
        </div>
      )}
    </section>
  );
}
