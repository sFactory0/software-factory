/**
 * Where Provider Sign-ins live: Factory Settings → Integrations → Providers (ADR 0125 amendment, ADR 0145).
 * This module stays free of React and client hooks so a server page can redirect with the same URLs the UI uses.
 */

/** Where an OpenCode Go API key is created, linked from its Sign-in. */
export const OPENCODE_CONSOLE_URL = "https://opencode.ai/console";

export const PROVIDERS_SETTINGS_SECTION = "providers";
export const PROVIDERS_SETTINGS_PATH = `/settings?section=${PROVIDERS_SETTINGS_SECTION}`;

/** The retired top-level route, kept only long enough to redirect existing bookmarks. */
export const PROVIDERS_LEGACY_PATH = "/providers";

/** The canonical URL of one Provider tab. */
export function providerTabHref(id: string): string {
  return `${PROVIDERS_SETTINGS_PATH}&provider=${encodeURIComponent(id)}`;
}

/** The canonical Settings URL for a Provider query; a missing value opens the default tab. */
export function providersSettingsHref(provider?: string | null): string {
  const value = provider?.trim();
  return value ? `${PROVIDERS_SETTINGS_PATH}&provider=${encodeURIComponent(value)}` : PROVIDERS_SETTINGS_PATH;
}

/** True while the Providers section is the active Settings section, or on the legacy route before its redirect. */
export function isProvidersSection(pathname: string, section: string | null | undefined): boolean {
  return (pathname === "/settings" && section === PROVIDERS_SETTINGS_SECTION) || pathname === PROVIDERS_LEGACY_PATH;
}
