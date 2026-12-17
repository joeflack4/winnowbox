import { CircleAlert, Info, TriangleAlert, type LucideIcon } from "lucide-react";
import type { ReactNode } from "react";
import { cn } from "@/lib/cn";

export type BannerTone = "info" | "warn" | "danger";

const tones: Record<BannerTone, { icon: LucideIcon; className: string }> = {
  info: { icon: Info, className: "border-info/25 bg-info/10 text-info" },
  warn: { icon: TriangleAlert, className: "border-warn/25 bg-warn/10 text-warn" },
  danger: { icon: CircleAlert, className: "border-danger/25 bg-danger/10 text-danger" },
};

export interface BannerProps {
  tone?: BannerTone;
  children: ReactNode;
  /** A link or button on the right. */
  action?: ReactNode;
  className?: string;
}

/** A full-width notice under the top bar, for modes and lost connections. */
export function Banner({ tone = "info", children, action, className }: BannerProps) {
  const { icon: Icon, className: toneClass } = tones[tone];
  return (
    <div
      role={tone === "danger" ? "alert" : "status"}
      className={cn("animate-fade-in flex items-center gap-3 rounded-xl border px-3 py-2 text-sm", toneClass, className)}
    >
      <Icon aria-hidden className="size-4 shrink-0" />
      <p className="min-w-0 flex-1 text-text/90">{children}</p>
      {action ? <div className="shrink-0 text-sm">{action}</div> : null}
    </div>
  );
}
