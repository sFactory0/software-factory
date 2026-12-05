/**
 * Extra hostnames the Next dev server may serve dev assets to (Next.js
 * `allowedDevOrigins`). Entries are comma-separated hostnames, as the Next
 * option expects: no scheme, port, path or query string.
 */
export function parseAllowedDevOrigins(value: string | undefined): string[] {
  return (value ?? "")
    .split(",")
    .map((origin) => origin.trim())
    .filter(Boolean);
}
