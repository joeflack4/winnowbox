import { useQueryClient } from "@tanstack/react-query";
import { api } from "@/api/client";
import { queryKeys } from "@/api/keys";
import type { Classification, ClassificationInput, Run, Settings, SettingsPatch } from "@/api/models";
import { useApiMutation } from "@/api/mutations";

/** Change the section order or the labels that are not groups. The page shows the server's answer. */
export function useUpdateSettings() {
  const client = useQueryClient();
  return useApiMutation<SettingsPatch, Settings>({
    send: (vars, ctx) => api.patch("/api/settings", vars, { idempotencyKey: ctx.key }),
    onSuccess: (data) => {
      client.setQueryData(queryKeys.settings, data);
      void client.invalidateQueries({ queryKey: queryKeys.inbox });
    },
    errorTitle: "Couldn't save the setting",
  });
}

/** Save the classification rules. The version rises on the server. */
export function useSaveClassification() {
  const client = useQueryClient();
  return useApiMutation<ClassificationInput, Classification>({
    send: (vars, ctx) => api.put("/api/classification", vars, { idempotencyKey: ctx.key }),
    onSuccess: (data) => client.setQueryData(queryKeys.classification, data),
    errorTitle: "Couldn't save the rules",
  });
}

/** Start a run that emails the owner the proposed skill text. */
export function useSendToClaude() {
  return useApiMutation<void, Run>({
    send: (_vars, ctx) => api.post("/api/classification/send-to-claude", undefined, { idempotencyKey: ctx.key }),
    errorTitle: "Couldn't send the rules to Claude",
  });
}

/** Record that the account skill now matches the saved rules. */
export function useMarkSynced() {
  const client = useQueryClient();
  return useApiMutation<void, Classification>({
    send: (_vars, ctx) => api.post("/api/classification/mark-synced", undefined, { idempotencyKey: ctx.key }),
    onSuccess: (data) => client.setQueryData(queryKeys.classification, data),
    errorTitle: "Couldn't mark the skill as synced",
  });
}

/** Start a run that lists the skills Claude can see. */
export function useRefreshSkills() {
  return useApiMutation<void, Run>({
    send: (_vars, ctx) => api.post("/api/skills/refresh", undefined, { idempotencyKey: ctx.key }),
    errorTitle: "Couldn't refresh the skills",
  });
}
