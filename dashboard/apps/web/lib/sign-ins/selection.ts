import { z } from "zod";
import { providerLabel } from "@/lib/provider-ui";
import { reasonLabel } from "./labels";
import { LaunchSignInLineSchema, type LaunchSignInLine } from "./types";

/** The `automatic` selection a launch sends for one Provider: one lease from its first eligible Sign-in (ADR 0214). */
export const AUTOMATIC = "automatic";

/** The explicit `none` selection a Shared Provider sends when zero accounts are checked: skip leasing (ADR 0214). */
export const NONE = "none";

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
