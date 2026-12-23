/** Whether a URL goes to the tool's own API. `base` is the API's address (api.ts's BASE, or the
 * page's own origin). */
export function isApiUrl(url: string, base: string): boolean {
  try {
    const u = new URL(url, window.location.href);
    const b = new URL(base || window.location.origin, window.location.href);
    return u.origin === b.origin && (u.pathname === "/api" || u.pathname.startsWith("/api/"));
  } catch {
    return false;
  }
}
