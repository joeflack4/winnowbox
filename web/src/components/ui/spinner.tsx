import { LoaderCircle } from "lucide-react";
import { cn } from "@/lib/cn";

/** A small spinning ring. Decorative: put the meaning in nearby text or an aria-label. */
export function Spinner({ className }: { className?: string }) {
  return <LoaderCircle aria-hidden className={cn("size-4 animate-spin text-muted", className)} />;
}
