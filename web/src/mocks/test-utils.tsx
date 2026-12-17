import { render } from "@testing-library/react";
import type { ReactElement } from "react";
import { MemoryRouter } from "react-router-dom";
import { Providers } from "@/app/providers";
import { SyncProvider } from "@/app/sync";
import { RunDetailsProvider } from "@/features/inbox/runs";

/**
 * jsdom lacks a few browser APIs that Radix menus and tooltips use. Call once per test file
 * (in a `beforeAll`) before opening a menu, dialog or tooltip.
 */
export function installDomPolyfills(): void {
  class ResizeObserverStub {
    observe() {}
    unobserve() {}
    disconnect() {}
  }
  const proto = Element.prototype as unknown as Record<string, unknown>;
  globalThis.ResizeObserver ??= ResizeObserverStub;
  proto.hasPointerCapture ??= () => false;
  proto.setPointerCapture ??= () => {};
  proto.releasePointerCapture ??= () => {};
  proto.scrollIntoView ??= () => {};
}

export interface RenderOptions {
  route?: string;
  /** Wrap in `SyncProvider` (syncs on mount). Off by default so a page test makes only its own requests. */
  withSync?: boolean;
}

/** Render a feature inside the app's providers and a memory router. */
export function renderWithApp(ui: ReactElement, { route = "/", withSync = false }: RenderOptions = {}) {
  const inner = <RunDetailsProvider>{ui}</RunDetailsProvider>;
  return render(
    <Providers>
      <MemoryRouter initialEntries={[route]}>{withSync ? <SyncProvider>{inner}</SyncProvider> : inner}</MemoryRouter>
    </Providers>,
  );
}
