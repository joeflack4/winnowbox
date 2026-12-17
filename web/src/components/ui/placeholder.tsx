import type { ReactNode } from "react";

interface PlaceholderProps {
  title: string;
  owner: string;
  children?: ReactNode;
}

/** Stand-in shown by a feature that is not built yet. Each owner deletes their uses of it. */
export function Placeholder({ title, owner, children }: PlaceholderProps) {
  return (
    <section
      aria-labelledby={`ph-${owner}`}
      className="rounded-xl border border-border bg-surface p-6 text-muted"
      data-testid={`placeholder-${owner}`}
    >
      <h2 id={`ph-${owner}`} className="mb-1 text-lg font-semibold text-text">
        {title}
      </h2>
      <p className="text-sm">Not built yet. Work package {owner}.</p>
      {children}
    </section>
  );
}
