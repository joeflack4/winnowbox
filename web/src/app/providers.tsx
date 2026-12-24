import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { useState, type ReactNode } from "react";
import { setUnauthorizedHandler } from "@/api/client";
import { queryKeys } from "@/api/keys";
import { ToastProvider } from "@/components/ui/toast";
import { TooltipProvider } from "@/components/ui/tooltip";

/**
 * App-wide providers: TanStack Query, tooltips and toasts. A 401 from any call refetches the
 * session, which also fails with 401, and the layout then redirects to the login page. A temporary
 * password is found the same way: the session says so, and the layout redirects.
 */
export function Providers({ children }: { children: ReactNode }) {
  const [client] = useState(() => {
    const created = new QueryClient({
      defaultOptions: { queries: { retry: false, refetchOnWindowFocus: false, staleTime: 15_000 } },
    });
    setUnauthorizedHandler(() => void created.invalidateQueries({ queryKey: queryKeys.session }));
    return created;
  });
  return (
    <QueryClientProvider client={client}>
      <TooltipProvider>
        <ToastProvider>{children}</ToastProvider>
      </TooltipProvider>
    </QueryClientProvider>
  );
}
