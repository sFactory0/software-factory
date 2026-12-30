/** The Providers of the Provider Registry, in dashboard order (ADR 0149). */
export type ProviderId = "codex" | "claude" | "antigravity" | "opencode";

export type ProviderCapability = "quota";

/** The Provider Registry's Sign-in sharing mode (ADR 0214): one consumer at a time, or any number at once. */
export type ProviderSharing = "exclusive" | "shared";

/** Non-React metadata per Provider: its tab label, sharing mode, and the capabilities the Quota Refresher uses. */
export interface ProviderUiData {
  id: ProviderId;
  /** The tab's label and the Quotas page's "Manage … sign-ins" link. */
  tabLabel: string;
  /** How many consumers may hold a Sign-in of this Provider at once. */
  sharing: ProviderSharing;
  /** Whether the Quota Refresher supports quota checks and pings for this Provider. */
  quota: boolean;
}

/** Canonical non-React UI metadata per Provider, in dashboard order (ADR 0148, ADR 0149). Every Sign-in is host-held. */
export const PROVIDER_UI_DATA = {
  codex: { id: "codex", tabLabel: "Codex", sharing: "exclusive", quota: true },
  claude: { id: "claude", tabLabel: "Claude", sharing: "exclusive", quota: true },
  antigravity: { id: "antigravity", tabLabel: "Antigravity", sharing: "shared", quota: true },
  opencode: { id: "opencode", tabLabel: "OpenCode", sharing: "shared", quota: true },
} as const satisfies Record<ProviderId, ProviderUiData>;

export type ProviderEntryData = (typeof PROVIDER_UI_DATA)[ProviderId];

export const PROVIDER_UI_LIST: readonly ProviderEntryData[] = Object.values(PROVIDER_UI_DATA);

export type ProviderIdFor<C extends ProviderCapability> = {
  [K in ProviderId]: (typeof PROVIDER_UI_DATA)[K][C] extends true ? K : never;
}[ProviderId];

/** Provider ids supporting the given capability, in dashboard order. */
export function providersFor<C extends ProviderCapability>(capability: C): readonly ProviderIdFor<C>[] {
  return PROVIDER_UI_LIST.filter((entry) => entry[capability]).map((entry) => entry.id) as ProviderIdFor<C>[];
}

/** Map a list of Provider ids to their display labels (`tabLabel`). */
export function providerLabelsFor<Id extends ProviderId>(ids: readonly Id[]): Record<Id, string> {
  return Object.fromEntries(ids.map((id) => [id, PROVIDER_UI_DATA[id].tabLabel])) as Record<Id, string>;
}

/** Display labels keyed by Provider id, derived from `PROVIDER_UI_DATA`. */
export const PROVIDER_LABELS: Record<ProviderId, string> = providerLabelsFor(
  PROVIDER_UI_LIST.map((entry) => entry.id),
);

/** A Provider's dashboard label, falling back safely to `id` for unknown or prototype keys. */
export function providerLabel(id: string): string {
  return Object.hasOwn(PROVIDER_LABELS, id) ? PROVIDER_LABELS[id as ProviderId] : id;
}

/** A Provider's Sign-in sharing mode, falling back to exclusive for an unknown Provider key. */
export function providerSharing(id: string): ProviderSharing {
  return Object.hasOwn(PROVIDER_UI_DATA, id) ? PROVIDER_UI_DATA[id as ProviderId].sharing : "exclusive";
}
