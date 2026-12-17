import { X } from "lucide-react";
import { Dialog as RadixDialog } from "radix-ui";
import type { ReactNode } from "react";
import { cn } from "@/lib/cn";
import { keepOpenForCombobox, useFocusReturn } from "./focus-return";

export interface SheetProps {
  open: boolean;
  onOpenChange: (open: boolean) => void;
  title: string;
  description?: string;
  children: ReactNode;
  className?: string;
}

/** A side panel on wide screens and a full-screen sheet at phone width (guide 9.9). */
export function Sheet({ open, onOpenChange, title, description, children, className }: SheetProps) {
  const focus = useFocusReturn();
  return (
    <RadixDialog.Root open={open} onOpenChange={onOpenChange}>
      <RadixDialog.Portal>
        <RadixDialog.Overlay className="animate-fade-in fixed inset-0 z-50 bg-bg/70 backdrop-blur-[2px]" />
        <RadixDialog.Content
          {...focus}
          onEscapeKeyDown={keepOpenForCombobox}
          {...(description ? {} : { "aria-describedby": undefined })}
          className={cn(
            "animate-sheet-in fixed inset-y-0 right-0 z-50 flex w-full flex-col border-l border-border-strong bg-surface shadow-sheet sm:max-w-md",
            className,
          )}
        >
          <div className="flex items-start justify-between gap-4 border-b border-border px-5 py-4">
            <div>
              <RadixDialog.Title className="font-serif text-lg font-semibold text-text">{title}</RadixDialog.Title>
              {description ? (
                <RadixDialog.Description className="mt-0.5 text-sm text-muted">{description}</RadixDialog.Description>
              ) : null}
            </div>
            <RadixDialog.Close aria-label="Close" className="rounded-md p-1 text-muted hover:bg-surface-3 hover:text-text">
              <X aria-hidden className="size-4" />
            </RadixDialog.Close>
          </div>
          <div className="min-h-0 flex-1 overflow-y-auto px-5 py-4">{children}</div>
        </RadixDialog.Content>
      </RadixDialog.Portal>
    </RadixDialog.Root>
  );
}
