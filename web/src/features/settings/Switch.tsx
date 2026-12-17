import { Switch as RadixSwitch } from "radix-ui";
import { cn } from "@/lib/cn";

export interface SwitchProps {
  checked: boolean;
  onCheckedChange: (checked: boolean) => void;
  /** The id of the element that names this switch. */
  labelledBy: string;
  describedBy?: string;
  disabled?: boolean;
}

/** An on/off switch (Radix gives `role="switch"` and the keyboard handling). */
export function Switch({ checked, onCheckedChange, labelledBy, describedBy, disabled }: SwitchProps) {
  return (
    <RadixSwitch.Root
      checked={checked}
      onCheckedChange={onCheckedChange}
      aria-labelledby={labelledBy}
      aria-describedby={describedBy}
      disabled={disabled}
      className={cn(
        "relative inline-flex h-6 w-11 shrink-0 cursor-pointer items-center rounded-full border border-border-strong bg-surface-3 transition-colors duration-150 focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-accent/60 data-[state=checked]:border-accent data-[state=checked]:bg-accent disabled:cursor-not-allowed disabled:opacity-50",
      )}
    >
      <RadixSwitch.Thumb className="block size-4 translate-x-1 rounded-full bg-text transition-transform duration-150 data-[state=checked]:translate-x-6 data-[state=checked]:bg-accent-fg" />
    </RadixSwitch.Root>
  );
}
