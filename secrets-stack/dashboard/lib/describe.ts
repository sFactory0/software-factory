/** A message for a server-rendered page's error, without the stack or the request. */
export function pageError(error: unknown): string {
  return error instanceof Error ? error.message : "The Secrets Store API is not reachable.";
}
