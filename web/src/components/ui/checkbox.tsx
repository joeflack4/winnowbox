import { Check, Minus } from "lucide-react";
import { useEffect, useRef, type InputHTMLAttributes, type Ref } from "react";
import { cn } from "@/lib/cn";

export interface CheckboxProps extends Omit<InputHTMLAttributes<HTMLInputElement>, "type"> {
  ref?: Ref<HTMLInputElement>;
  /** "Some, not all": drawn as a dash and announced as mixed. The checked state is ignored while it is set. */
  indeterminate?: boolean;
}

/** A native checkbox, restyled. Give it an `aria-label` when there is no visible label. */
export function Checkbox({ className, ref, indeterminate, ...props }: CheckboxProps) {
  const own = useRef<HTMLInputElement | null>(null);
  useEffect(() => {
    if (own.current) own.current.indeterminate = Boolean(indeterminate);
  }, [indeterminate]);
  return (
    <span className={cn("relative inline-flex size-[1.125rem] shrink-0", className)}>
      <input
        ref={(node) => {
          own.current = node;
          if (typeof ref === "function") ref(node);
          else if (ref) ref.current = node;
        }}
        type="checkbox"
        aria-checked={indeterminate ? "mixed" : undefined}
        className="peer size-full cursor-pointer appearance-none rounded-[5px] border border-border-strong bg-surface transition-colors duration-150 checked:border-accent checked:bg-accent indeterminate:border-accent indeterminate:bg-accent hover:border-muted disabled:cursor-not-allowed disabled:opacity-40"
        {...props}
      />
      <Minus
        aria-hidden
        strokeWidth={3}
        className="pointer-events-none absolute inset-0 m-auto size-3 text-accent-fg opacity-0 transition-opacity peer-indeterminate:opacity-100"
      />
      <Check
        aria-hidden
        strokeWidth={3}
        className="pointer-events-none absolute inset-0 m-auto size-3 text-accent-fg opacity-0 transition-opacity peer-checked:opacity-100"
      />
    </span>
  );
}
