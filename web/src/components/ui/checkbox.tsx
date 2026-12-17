import { Check } from "lucide-react";
import type { InputHTMLAttributes, Ref } from "react";
import { cn } from "@/lib/cn";

export interface CheckboxProps extends Omit<InputHTMLAttributes<HTMLInputElement>, "type"> {
  ref?: Ref<HTMLInputElement>;
}

/** A native checkbox, restyled. Give it an `aria-label` when there is no visible label. */
export function Checkbox({ className, ref, ...props }: CheckboxProps) {
  return (
    <span className={cn("relative inline-flex size-[1.125rem] shrink-0", className)}>
      <input
        ref={ref}
        type="checkbox"
        className="peer size-full cursor-pointer appearance-none rounded-[5px] border border-border-strong bg-surface transition-colors duration-150 checked:border-accent checked:bg-accent hover:border-muted disabled:cursor-not-allowed disabled:opacity-40"
        {...props}
      />
      <Check
        aria-hidden
        strokeWidth={3}
        className="pointer-events-none absolute inset-0 m-auto size-3 text-accent-fg opacity-0 transition-opacity peer-checked:opacity-100"
      />
    </span>
  );
}
