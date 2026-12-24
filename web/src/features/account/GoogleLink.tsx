/** A plain link, not a button: the server sends the browser to Google. Show it only when `public-config` says so. */
export function GoogleLink() {
  return (
    <a href="/api/auth/google/start" className="block text-center text-sm font-medium text-accent hover:underline">
      Continue with Google
    </a>
  );
}
