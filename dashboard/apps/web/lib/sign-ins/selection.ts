import { z } from "zod";
import { providerLabel } from "@/lib/provider-ui";
import { reasonLabel } from "./labels";
import { LaunchSignInLineSchema, type EligibilitySignIn, type LaunchSignInLine } from "./types";

/** The choice a launch or automation form holds for one Provider: Automatic, or one Sign-in id (spec section 15). */
export const AUTOMATIC = "automatic";
export type SignInChoice = string;

/** Ready and not being removed: a Sign-in an automation can wait on, even while a lease or login holds it. */
export function isUsable(entry: EligibilitySignIn): boolean {
  return entry.state === "ready" && entry.reason !== "removal_pending";
}

/** The Sign-in Automatic leases now: the first eligible one, in the backend's primary order. */
export function automaticChoice(entries: readonly EligibilitySignIn[]): EligibilitySignIn | null {
  return entries.find((entry) => entry.eligible) ?? null;
}

/** The Automatic option's text: names the Sign-in it would lease now, or says none is eligible. */
export function automaticLabel(entries: readonly EligibilitySignIn[]): string {
  const first = automaticChoice(entries);
  return first ? `Automatic (${first.name})` : "Automatic (no Sign-in is eligible now)";
}

/** One Sign-in option's text: its name when eligible, its name and reason when it is not. */
export function signInOptionLabel(entry: EligibilitySignIn): string {
  return entry.eligible ? entry.name : `${entry.name} · ${reasonLabel(entry.reason, entry.state)}`;
}

/** An automation model's stored Sign-in: a null `sign_in_id` is Automatic. */
export const choiceOf = (signInId: string | null | undefined): SignInChoice => signInId ?? AUTOMATIC;
export const signInIdOf = (choice: SignInChoice): string | null => (choice === AUTOMATIC ? null : choice);

const LaunchResponseSignInsSchema = z.object({ sign_ins: z.array(LaunchSignInLineSchema).default([]) });

/** The per-Provider lines a launch response reports (spec section 15). An older response reports none. */
export function launchSignInLines(response: unknown): LaunchSignInLine[] {
  const parsed = LaunchResponseSignInsSchema.safeParse(response);
  return parsed.success ? parsed.data.sign_ins : [];
}

/** One launch line in words: "Codex Sign-in: Work", or "Codex Sign-in: none (reason)" when nothing was leased. */
export function launchSignInText(line: LaunchSignInLine): string {
  const title = providerLabel(line.provider);
  return line.sign_in_id
    ? `${title} Sign-in: ${line.name || line.sign_in_id}`
    : `${title} Sign-in: none (${reasonLabel(line.reason)})`;
}

/**
 * One text per launch line, in order. A Provider leased to several accounts names each account, and its primary one;
 * a Provider with one line reads exactly as `launchSignInText` does.
 */
export function launchSignInTexts(lines: readonly LaunchSignInLine[]): string[] {
  const linesPerProvider = new Map<string, number>();
  for (const line of lines) linesPerProvider.set(line.provider, (linesPerProvider.get(line.provider) ?? 0) + 1);
  return lines.map((line) => {
    const several = (linesPerProvider.get(line.provider) ?? 0) > 1;
    if (!several || !line.sign_in_id || !line.account_name) return launchSignInText(line);
    const primary = line.primary ? " (primary)" : "";
    return `${providerLabel(line.provider)} Sign-in: ${line.account_name} · ${line.name || line.sign_in_id}${primary}`;
  });
}
