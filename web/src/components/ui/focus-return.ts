import { useRef } from "react";

const TABBABLE = 'button:not([disabled]), a[href], input:not([disabled]), select:not([disabled]), textarea:not([disabled]), [tabindex]:not([tabindex="-1"])';

/** What had focus when a dialog opened, and what sat around it, in case it is gone when the dialog closes. */
interface Origin {
  element: HTMLElement;
  neighbours: Element[];
  ancestors: HTMLElement[];
}

let lastFocused: HTMLElement | null = null;
if (typeof document !== "undefined") {
  document.addEventListener("focusin", (event) => {
    const target = event.target;
    if (target instanceof HTMLElement && target !== document.body && !target.closest('[role="dialog"], [role="alertdialog"], [role="menu"]')) {
      lastFocused = target;
    }
  });
}

/** The element to return to: a menu item stands for the button that opened its menu. */
function openerOf(active: Element | null): HTMLElement | null {
  let element = active instanceof HTMLElement && active !== document.body ? active : lastFocused;
  const menu = element?.closest('[role="menu"]');
  const trigger = menu?.getAttribute("aria-labelledby");
  if (trigger) element = document.getElementById(trigger) ?? lastFocused;
  return element && element.isConnected ? element : null;
}

function capture(): Origin | null {
  const element = openerOf(document.activeElement);
  if (!element) return null;
  const item = element.closest('li, tr, [role="row"], [role="listitem"]');
  const neighbours = [item?.nextElementSibling, item?.previousElementSibling].filter((node): node is Element => !!node);
  const ancestors: HTMLElement[] = [];
  for (let node = element.parentElement; node && node !== document.body; node = node.parentElement) ancestors.push(node);
  return { element, neighbours, ancestors };
}

function focusWithin(container: Element): boolean {
  const target = container.matches(TABBABLE) ? container : container.querySelector<HTMLElement>(TABBABLE);
  if (!(target instanceof HTMLElement)) return false;
  target.focus();
  return document.activeElement === target;
}

/** Focus the opener; if it is gone (a deleted row), the next or previous row, then the nearest surviving container. */
function restore(origin: Origin | null): void {
  if (!origin) return;
  if (origin.element.isConnected) {
    origin.element.focus();
    if (document.activeElement === origin.element) return;
  }
  for (const node of origin.neighbours) if (node.isConnected && focusWithin(node)) return;
  for (const node of origin.ancestors) if (node.isConnected && focusWithin(node)) return;
}

/**
 * Remember what had focus when a Radix dialog opened and give focus back when it closes. The app's dialogs are
 * controlled, with no Radix Trigger, so Radix has nowhere to return focus to. Spread the result on the content.
 */
export function useFocusReturn() {
  const origin = useRef<Origin | null>(null);
  return {
    onOpenAutoFocus: () => {
      origin.current = capture();
    },
    onCloseAutoFocus: (event: Event) => {
      event.preventDefault();
      restore(origin.current);
      origin.current = null;
    },
  };
}

/**
 * Escape closes an open pop-up list (a combobox's suggestions) and nothing else: pass this as the dialog's
 * `onEscapeKeyDown`, which keeps the dialog open while the focused combobox is expanded.
 */
export function keepOpenForCombobox(event: KeyboardEvent): void {
  const active = document.activeElement;
  if (active?.getAttribute("role") === "combobox" && active.getAttribute("aria-expanded") === "true") event.preventDefault();
}
