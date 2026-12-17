/** Where to go after signing in: only a path inside this app, never another site or the sign-in page itself. */
export function safeTarget(from: unknown): string {
  if (typeof from !== "string" || !from.startsWith("/") || from.startsWith("//")) return "/";
  if (from.includes("\\") || [...from].some((ch) => ch.charCodeAt(0) < 32)) return "/";
  const path = from.split(/[?#]/)[0] ?? "";
  return path === "/login" || path.startsWith("/login/") ? "/" : from;
}
