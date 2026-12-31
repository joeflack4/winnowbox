/** One place for every TanStack Query key, so features invalidate each other's data safely. */
export const queryKeys = {
  session: ["session"] as const,
  status: ["status"] as const,
  inbox: ["inbox"] as const,
  /** Signed text from the last sync, that a server which has just started continues from. */
  checkpoint: ["checkpoint"] as const,
  labels: ["labels"] as const,
  actions: ["actions"] as const,
  /** The active-run poll. */
  runsActive: ["runs", "active"] as const,
  /** The newest runs, for the Runs page. */
  runsAll: ["runs", "all"] as const,
  run: (id: string) => ["runs", id] as const,
  thread: (id: string) => ["thread", id] as const,
  skills: ["skills"] as const,
  pipelineSteps: ["pipeline-steps"] as const,
  settings: ["settings"] as const,
  gmailConnection: ["gmail-connection"] as const,
  billing: ["billing"] as const,
  classification: ["classification"] as const,
  publicConfig: ["public-config"] as const,
  ownerAccounts: ["owner-accounts"] as const,
  aiSettings: ["ai-settings"] as const,
  hostedAi: ["ai-hosted"] as const,
  freshStart: ["fresh-start", "overview"] as const,
  /** Every list of suggestions of one run; add a status and a label for one list. */
  proposals: (runId: string) => ["fresh-start", "proposals", runId] as const,
};
