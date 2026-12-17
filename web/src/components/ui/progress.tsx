import { cn } from "@/lib/cn";

export interface ProgressProps {
  /** Both given: a bar that fills. Missing: an indeterminate bar. */
  done?: number;
  total?: number;
  label: string;
  className?: string;
}

/** A thin progress bar. */
export function Progress({ done, total, label, className }: ProgressProps) {
  const known = typeof done === "number" && typeof total === "number" && total > 0;
  const percent = known ? Math.min(100, Math.round((done / total) * 100)) : undefined;
  return (
    <div
      role="progressbar"
      aria-label={label}
      aria-valuemin={0}
      aria-valuemax={100}
      aria-valuenow={percent}
      className={cn("h-0.5 w-full overflow-hidden rounded-full bg-surface-3", className)}
    >
      <div
        className={cn("h-full rounded-full bg-accent transition-[width] duration-300", !known && "animate-shimmer w-1/3")}
        style={known ? { width: `${percent}%` } : undefined}
      />
    </div>
  );
}
