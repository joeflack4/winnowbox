import type { LucideIcon } from "lucide-react";
import type { ButtonHTMLAttributes, Ref } from "react";
import { cn } from "@/lib/cn";
import { Spinner } from "./spinner";
import { Tooltip } from "./tooltip";

export interface IconButtonProps extends Omit<ButtonHTMLAttributes<HTMLButtonElement>, "children"> {
  icon: LucideIcon;
  /** Accessible name and tooltip text. */
  label: string;
  /**
   * Why the button cannot be used right now. It stays focusable (so the tooltip can say why),
   * is marked aria-disabled, and ignores clicks. Use `disabled` for "busy".
   */
  unavailableReason?: string;
  loading?: boolean;
  active?: boolean;
  ref?: Ref<HTMLButtonElement>;
}

/** An icon-only button with a tooltip and an accessible name. */
export function IconButton({
  icon: Icon,
  label,
  unavailableReason,
  loading,
  active,
  disabled,
  onClick,
  className,
  type = "button",
  ref,
  ...props
}: IconButtonProps) {
  const unavailable = Boolean(unavailableReason);
  return (
    <Tooltip content={unavailableReason ? `${label}: ${unavailableReason}` : label}>
      <button
        ref={ref}
        type={type}
        aria-label={label}
        aria-disabled={unavailable || undefined}
        disabled={disabled || loading}
        onClick={unavailable ? undefined : onClick}
        className={cn(
          "inline-flex size-8 shrink-0 items-center justify-center rounded-lg text-muted transition-[background-color,color,transform] duration-150 hover:bg-surface-3 hover:text-text active:scale-95 disabled:pointer-events-none disabled:opacity-40 aria-disabled:cursor-not-allowed aria-disabled:opacity-40 aria-disabled:hover:bg-transparent aria-disabled:hover:text-muted",
          active && "bg-surface-3 text-text",
          className,
        )}
        {...props}
      >
        {loading ? <Spinner /> : <Icon aria-hidden className="size-[1.0625rem]" strokeWidth={1.75} />}
      </button>
    </Tooltip>
  );
}
