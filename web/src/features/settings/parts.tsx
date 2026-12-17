import type { UseQueryResult } from "@tanstack/react-query";
import type { ReactNode } from "react";
import { Button } from "@/components/ui/button";
import { Skeleton } from "@/components/ui/skeleton";
import { cn } from "@/lib/cn";

/** The page title block shared by the three pages. */
export function PageHeader({ title, intro }: { title: string; intro: ReactNode }) {
  return (
    <header className="mb-5">
      <h1 className="font-serif text-2xl font-semibold tracking-tight text-text">{title}</h1>
      <p className="mt-1 max-w-prose text-sm text-muted">{intro}</p>
    </header>
  );
}

/** A titled card. `id` names the section for screen readers. */
export function Card({ id, title, intro, children, className }: { id: string; title: string; intro?: ReactNode; children: ReactNode; className?: string }) {
  return (
    <section aria-labelledby={id} className={cn("rounded-2xl border border-border bg-surface p-4 sm:p-5", className)}>
      <h2 id={id} className="font-serif text-lg font-semibold text-text">
        {title}
      </h2>
      {intro ? <div className="mt-1 max-w-prose text-sm text-muted">{intro}</div> : null}
      <div className="mt-4">{children}</div>
    </section>
  );
}

export function ListSkeleton({ rows = 3 }: { rows?: number }) {
  return (
    <div aria-busy="true" aria-label="Loading" role="status" className="space-y-2">
      {Array.from({ length: rows }, (_, index) => (
        <Skeleton key={index} className="h-10 w-full" />
      ))}
    </div>
  );
}

export function LoadError({ what, onRetry }: { what: string; onRetry: () => void }) {
  return (
    <div role="alert" className="flex flex-wrap items-center gap-3 rounded-xl border border-danger/30 bg-danger/10 p-3 text-sm text-danger">
      <span className="flex-1">Couldn&rsquo;t load {what}.</span>
      <Button size="sm" onClick={onRetry}>
        Try again
      </Button>
    </div>
  );
}

/** Shows a skeleton while a query loads, an error with Try again if it failed, else `children(data)`. */
export function Gate<T>({ query, what, rows, children }: { query: UseQueryResult<T>; what: string; rows?: number; children: (data: T) => ReactNode }) {
  if (query.data !== undefined) return <>{children(query.data)}</>;
  if (query.isError) return <LoadError what={what} onRetry={() => void query.refetch()} />;
  return <ListSkeleton rows={rows} />;
}
