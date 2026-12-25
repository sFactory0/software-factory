/**
 * HTTP Basic credentials for the Secrets Dashboard. The operator login is the Factory Dashboard's shared
 * WEB_UI_USERNAME and WEB_UI_PASSWORD (ADR 0103). The comparison runs over every byte, so a wrong
 * credential takes the same time whichever byte is wrong.
 */

export function parseBasic(header: string | null): { user: string; pass: string } | null {
  if (!header || !header.toLowerCase().startsWith("basic ")) {
    return null;
  }
  let binary: string;
  try {
    binary = atob(header.slice("basic ".length).trim());
  } catch {
    return null;
  }
  const bytes = Uint8Array.from(binary, (character) => character.charCodeAt(0));
  const text = new TextDecoder().decode(bytes);
  const separator = text.indexOf(":");
  if (separator < 0) {
    return null;
  }
  return { user: text.slice(0, separator), pass: text.slice(separator + 1) };
}

export function constantTimeEqual(left: string, right: string): boolean {
  const a = new TextEncoder().encode(left);
  const b = new TextEncoder().encode(right);
  let difference = a.length ^ b.length;
  const length = Math.max(a.length, b.length);
  for (let index = 0; index < length; index += 1) {
    difference |= (a[index] ?? 0) ^ (b[index] ?? 0);
  }
  return difference === 0;
}

export function isAuthorized(header: string | null, expectedUser: string, expectedPass: string): boolean {
  const credentials = parseBasic(header);
  if (!credentials) {
    return false;
  }
  const userMatches = constantTimeEqual(credentials.user, expectedUser);
  const passMatches = constantTimeEqual(credentials.pass, expectedPass);
  return userMatches && passMatches;
}

/** Basic credentials for the server-to-server call, encoded as UTF-8 so non-ASCII passwords survive. */
export function basicHeader(user: string, pass: string): string {
  const bytes = new TextEncoder().encode(`${user}:${pass}`);
  const binary = Array.from(bytes, (byte) => String.fromCharCode(byte)).join("");
  return `Basic ${btoa(binary)}`;
}
