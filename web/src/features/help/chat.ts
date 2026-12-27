/** The robot keeps its conversation in this tab's storage, under this prefix. It must not outlive the person's session. */
export function forgetHelpChat(): void {
  try {
    for (const key of Object.keys(window.sessionStorage)) {
      if (key.startsWith("multipaas-help:")) window.sessionStorage.removeItem(key);
    }
  } catch {
    // storage blocked: nothing was kept
  }
}
