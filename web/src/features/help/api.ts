import { useQuery } from "@tanstack/react-query";
import { api } from "@/api/client";

/**
 * The help assistant's own routes are a pass-through of the help service's contract, so they are not in
 * `docs/api/openapi.yaml`. This app reads only whether there is one.
 */
export function useHelpEnabled(): boolean | undefined {
  return useQuery({
    queryKey: ["help", "config"],
    queryFn: () => api.get<{ enabled: boolean }>("/api/help/config"),
    staleTime: 5 * 60_000,
  }).data?.enabled;
}
