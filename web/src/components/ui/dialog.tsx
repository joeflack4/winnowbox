import { X } from "lucide-react";
import { AlertDialog, Dialog as RadixDialog } from "radix-ui";
import type { ReactNode } from "react";
import { cn } from "@/lib/cn";
import { Button } from "./button";
import { keepOpenForCombobox, useFocusReturn } from "./focus-return";

const overlay = "animate-fade-in fixed inset-0 z-50 bg-bg/70 backdrop-blur-[2px]";

export interface DialogProps {
  open: boolean;
  onOpenChange: (open: boolean) => void;
  title: string;
  description?: string;
  children: ReactNode;
  className?: string;
}

/** A centred modal with focus trapping from Radix. */
export function Dialog({ open, onOpenChange, title, description, children, className }: DialogProps) {
  const focus = useFocusReturn();
  return (
    <RadixDialog.Root open={open} onOpenChange={onOpenChange}>
      <RadixDialog.Portal>
        <RadixDialog.Overlay className={overlay} />
        <RadixDialog.Content
          {...focus}
          onEscapeKeyDown={keepOpenForCombobox}
          {...(description ? {} : { "aria-describedby": undefined })}
          className={cn(
            "animate-rise fixed top-1/2 left-1/2 z-50 max-h-[85vh] w-[calc(100vw-1.5rem)] max-w-lg -translate-x-1/2 -translate-y-1/2 overflow-y-auto rounded-2xl border border-border-strong bg-surface p-5 shadow-pop",
            className,
          )}
        >
          <div className="mb-3 flex items-start justify-between gap-4">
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
          {children}
        </RadixDialog.Content>
      </RadixDialog.Portal>
    </RadixDialog.Root>
  );
}

export interface ConfirmDialogProps {
  open: boolean;
  onOpenChange: (open: boolean) => void;
  title: string;
  description: string;
  confirmLabel: string;
  /** `danger` for delete. */
  tone?: "primary" | "danger";
  onConfirm: () => void;
}

/** "Are you sure?" with Cancel focused first, so Enter never deletes by accident. */
export function ConfirmDialog({ open, onOpenChange, title, description, confirmLabel, tone = "danger", onConfirm }: ConfirmDialogProps) {
  const focus = useFocusReturn();
  return (
    <AlertDialog.Root open={open} onOpenChange={onOpenChange}>
      <AlertDialog.Portal>
        <AlertDialog.Overlay className={overlay} />
        <AlertDialog.Content
          {...focus}
          className="animate-rise fixed top-1/2 left-1/2 z-50 w-[calc(100vw-1.5rem)] flex max-h-[calc(100dvh-1.5rem)] max-w-sm -translate-x-1/2 -translate-y-1/2 flex-col overflow-y-auto rounded-2xl border border-border-strong bg-surface p-5 shadow-pop">
          <AlertDialog.Title className="font-serif text-lg font-semibold text-text">{title}</AlertDialog.Title>
          {/* A long text scrolls by itself, so the title and the buttons stay on a small screen. */}
          <AlertDialog.Description className="mt-1 min-h-16 overflow-y-auto text-sm text-muted">{description}</AlertDialog.Description>
          <div className="mt-5 flex justify-end gap-2">
            <AlertDialog.Cancel asChild>
              <Button variant="ghost">Cancel</Button>
            </AlertDialog.Cancel>
            <AlertDialog.Action asChild>
              <Button variant={tone === "danger" ? "danger" : "primary"} onClick={onConfirm}>
                {confirmLabel}
              </Button>
            </AlertDialog.Action>
          </div>
        </AlertDialog.Content>
      </AlertDialog.Portal>
    </AlertDialog.Root>
  );
}
