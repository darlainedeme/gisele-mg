// The runs list's query: the internal runs and a status, each only when asked for, so Home's
// default list keeps its address and the filters apply before the server's cap.

/** `?internal=1&status=done`, or the parts asked for, or nothing. */
export function runsQuery(internal: boolean, status?: string): string {
  const q = [internal ? "internal=1" : "", status ? `status=${encodeURIComponent(status)}` : ""].filter(Boolean);
  return q.length ? `?${q.join("&")}` : "";
}
