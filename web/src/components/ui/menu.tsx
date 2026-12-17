import { Check, type LucideIcon } from "lucide-react";
import { DropdownMenu } from "radix-ui";
import type { ReactNode } from "react";
import { cn } from "@/lib/cn";

/** Dropdown menu parts with the app's styling. `Menu` is the Radix root. */
export const Menu = DropdownMenu.Root;
export const MenuTrigger = DropdownMenu.Trigger;

export function MenuContent({ children, className }: { children: ReactNode; className?: string }) {
  return (
    <DropdownMenu.Portal>
      <DropdownMenu.Content
        align="end"
        sideOffset={6}
        className={cn(
          "animate-fade-in z-[80] min-w-52 overflow-hidden rounded-xl border border-border-strong bg-surface-2 p-1 shadow-pop",
          className,
        )}
      >
        {children}
      </DropdownMenu.Content>
    </DropdownMenu.Portal>
  );
}

export interface MenuItemProps {
  icon?: LucideIcon;
  children: ReactNode;
  onSelect?: () => void;
  disabled?: boolean;
  /** Shown as small text on the right, for example why the item is off. */
  hint?: string;
  tone?: "default" | "danger";
}

export function MenuItem({ icon: Icon, children, onSelect, disabled, hint, tone = "default" }: MenuItemProps) {
  return (
    <DropdownMenu.Item
      disabled={disabled}
      onSelect={onSelect}
      className={cn(
        "flex cursor-pointer items-center gap-2.5 rounded-lg px-2.5 py-1.5 text-sm outline-none select-none data-[disabled]:cursor-not-allowed data-[disabled]:opacity-45 data-[highlighted]:bg-surface-3",
        tone === "danger" ? "text-danger" : "text-text",
      )}
    >
      {Icon ? <Icon aria-hidden className="size-4 shrink-0 text-muted" strokeWidth={1.75} /> : null}
      <span className="flex-1">{children}</span>
      {hint ? <span className="text-xs text-muted">{hint}</span> : null}
    </DropdownMenu.Item>
  );
}

export const MenuSeparator = () => <DropdownMenu.Separator className="my-1 h-px bg-border" />;

/** A checkable choice (announced as checked or not). Selecting it runs `onSelect` and closes the menu. */
export function MenuCheckItem({
  checked,
  children,
  onSelect,
  icon: Icon,
  keepOpen,
}: {
  checked: boolean;
  children: ReactNode;
  onSelect?: () => void;
  icon?: LucideIcon;
  /** Leave the menu open after selecting, for picking several. */
  keepOpen?: boolean;
}) {
  return (
    <DropdownMenu.CheckboxItem
      checked={checked}
      onSelect={(event) => {
        if (keepOpen) event.preventDefault();
        onSelect?.();
      }}
      className="flex cursor-pointer items-center gap-2.5 rounded-lg px-2.5 py-1.5 text-sm text-text outline-none select-none data-[highlighted]:bg-surface-3"
    >
      {Icon ? <Icon aria-hidden className="size-4 shrink-0 text-muted" strokeWidth={1.75} /> : null}
      <span className="flex-1">{children}</span>
      <DropdownMenu.ItemIndicator>
        <Check aria-hidden className="size-4 text-accent" strokeWidth={2.25} />
      </DropdownMenu.ItemIndicator>
    </DropdownMenu.CheckboxItem>
  );
}
