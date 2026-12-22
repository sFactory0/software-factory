/** Whether an address's domain ends in `.test`, the reserved TLD for local test names (RFC 2606). */
export function isLocalTestEmail(email: string): boolean {
  return /@[^@\s]*\.test$/i.test(email.trim());
}

/**
 * The warning under the email for an address that is not a `.test` address. It never blocks a save (ADR 0234, decision
 * 10). An address without an `@` gets no note: the save refuses it with the validator's own message.
 */
export function factoryTestUserEmailNote(email: string): string | null {
  const clean = email.trim();
  if (!clean.includes("@") || isLocalTestEmail(clean)) return null;
  return "Not a .test address. Saving is still allowed, but a .test address keeps this identity obviously local.";
}

/** The line under the switch: whether the identity is on, and what run-project still needs before it can sign in. */
export function factoryTestUserStatus(enabled: boolean, emailSaved: boolean, passwordSaved: boolean): string {
  if (!enabled) return "Off. run-project does not sign in as this user.";
  const missing = [...(emailSaved ? [] : ["an email"]), ...(passwordSaved ? [] : ["a password"])];
  if (missing.length > 0) return `On, but run-project cannot sign in until you save ${missing.join(" and ")}.`;
  return "On. run-project signs in as this user on local sandboxes.";
}
