import { CircleAlert, CircleCheck, Info, X } from "lucide-react";
import { Toast } from "radix-ui";
import { createContext, useCallback, useContext, useMemo, useRef, useState, type ReactNode } from "react";
import { cn } from "@/lib/cn";

export type ToastTone = "neutral" | "ok" | "danger" | "info";

export interface ToastOptions {
  title: string;
  description?: string;
  tone?: ToastTone;
  /** One optional button, for example "Details". */
  action?: { label: string; onClick: () => void };
  /** Milliseconds; errors stay longer by default. */
  duration?: number;
}

interface ToastItem extends ToastOptions {
  id: number;
}

interface ToastApi {
  /** Show a toast. Returns its ID. */
  toast: (options: ToastOptions) => number;
  dismiss: (id: number) => void;
}

const ToastContext = createContext<ToastApi | null>(null);

const tones: Record<ToastTone, { icon: typeof Info; className: string }> = {
  neutral: { icon: Info, className: "text-muted" },
  info: { icon: Info, className: "text-info" },
  ok: { icon: CircleCheck, className: "text-ok" },
  danger: { icon: CircleAlert, className: "text-danger" },
};

/** Toasts for the whole app. Radix gives the live region, the swipe and the F8 hotkey. */
export function ToastProvider({ children }: { children: ReactNode }) {
  const [items, setItems] = useState<ToastItem[]>([]);
  const nextId = useRef(0);

  const dismiss = useCallback((id: number) => setItems((all) => all.filter((item) => item.id !== id)), []);
  const toast = useCallback((options: ToastOptions) => {
    nextId.current += 1;
    const id = nextId.current;
    setItems((all) => [...all.slice(-3), { ...options, id }]);
    return id;
  }, []);
  const api = useMemo(() => ({ toast, dismiss }), [toast, dismiss]);

  return (
    <ToastContext.Provider value={api}>
      <Toast.Provider swipeDirection="right" label="Notification">
        {children}
        {items.map((item) => {
          const tone = tones[item.tone ?? "neutral"];
          const Icon = tone.icon;
          return (
            <Toast.Root
              key={item.id}
              duration={item.duration ?? (item.tone === "danger" ? 9000 : 4500)}
              onOpenChange={(open) => !open && dismiss(item.id)}
              className="animate-toast-in flex items-start gap-3 rounded-xl border border-border-strong bg-surface-2 p-3 pr-2 shadow-pop"
            >
              <Icon aria-hidden className={cn("mt-0.5 size-4 shrink-0", tone.className)} />
              <div className="min-w-0 flex-1">
                <Toast.Title className="text-sm font-medium text-text">{item.title}</Toast.Title>
                {item.description ? (
                  <Toast.Description className="mt-0.5 text-sm text-muted">{item.description}</Toast.Description>
                ) : null}
              </div>
              {item.action ? (
                <Toast.Action altText={item.action.label} asChild>
                  <button
                    type="button"
                    onClick={item.action.onClick}
                    className="rounded-md px-2 py-1 text-sm font-medium text-accent hover:bg-accent/10"
                  >
                    {item.action.label}
                  </button>
                </Toast.Action>
              ) : null}
              <Toast.Close aria-label="Dismiss" className="rounded-md p-1 text-muted hover:bg-surface-3 hover:text-text">
                <X aria-hidden className="size-4" />
              </Toast.Close>
            </Toast.Root>
          );
        })}
        <Toast.Viewport className="fixed inset-x-3 bottom-3 z-[100] m-0 flex list-none flex-col gap-2 p-0 outline-none sm:inset-x-auto sm:right-4 sm:bottom-4 sm:w-96" />
      </Toast.Provider>
    </ToastContext.Provider>
  );
}

/** `const { toast } = useToast(); toast({ title: "Archived", tone: "ok" })`. */
export function useToast(): ToastApi {
  const api = useContext(ToastContext);
  if (!api) throw new Error("useToast needs <ToastProvider> (it is part of <Providers>)");
  return api;
}
