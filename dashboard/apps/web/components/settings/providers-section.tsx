"use client";

import { useRouter } from "next/navigation";
import { PROVIDER_PANEL_ID, ProviderTabList, providerTabDomId } from "@/components/provider-tab-list";
import { providerTabHref, useActiveProviderTab } from "@/components/provider-tabs";
import { PROVIDERS_SECTION_ID, SettingsSection } from "./section-nav";

/**
 * Factory Settings → Integrations → Providers (ADR 0125 amendment): one tab per Provider, each listing its Provider
 * Account cards. `tabHref` keeps the tabs on a host page, such as the first-run `/setup`, instead of sending them to Settings.
 */
export function ProvidersSection({ tabHref = providerTabHref }: { tabHref?: (id: string) => string } = {}) {
  const router = useRouter();
  const active = useActiveProviderTab();
  const Panel = active.Panel;

  return (
    <SettingsSection
      id={PROVIDERS_SECTION_ID}
      title="Providers"
      groupLabel="Integrations"
      headingLevel={2}
      description="Manage the saved Sign-ins that sandboxes, automations, and the Quota Refresher lease for each Provider. Sign-ins are held by the Factory Host."
    >
      <ProviderTabList
        activeId={active.id}
        onSelect={(id) => {
          if (id !== active.id) router.replace(tabHref(id), { scroll: false });
        }}
      />
      <div role="tabpanel" id={PROVIDER_PANEL_ID} aria-labelledby={providerTabDomId(active.id)}>
        <Panel key={active.id} />
      </div>
    </SettingsSection>
  );
}
