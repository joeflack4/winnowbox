import { Tooltip as RadixTooltip } from "radix-ui";
import type { ReactNode } from "react";

/** Wrap the app once (done in <Providers>). */
export function TooltipProvider({ children }: { children: ReactNode }) {
  return (
    <RadixTooltip.Provider delayDuration={350} skipDelayDuration={150}>
      {children}
    </RadixTooltip.Provider>
  );
}

/** A tooltip around one focusable child. Keyboard focus shows it too. */
export function Tooltip({ content, children }: { content: ReactNode; children: ReactNode }) {
  return (
    <RadixTooltip.Root>
      <RadixTooltip.Trigger asChild>{children}</RadixTooltip.Trigger>
      <RadixTooltip.Portal>
        <RadixTooltip.Content
          side="top"
          sideOffset={6}
          className="animate-fade-in z-[90] max-w-64 rounded-md border border-border-strong bg-surface-3 px-2 py-1 text-xs text-text shadow-pop"
        >
          {content}
        </RadixTooltip.Content>
      </RadixTooltip.Portal>
    </RadixTooltip.Root>
  );
}
