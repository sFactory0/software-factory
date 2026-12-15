"use client";

import { Suspense, type ComponentType, type ReactNode } from "react";
import { usePathname, useSearchParams } from "next/navigation";
import { DeviceSignInsSection } from "@/components/device-sign-ins-section";
import { ProviderAccountsPanel } from "@/components/sign-ins/provider-accounts-panel";
import { useProviderManifest } from "@/hooks/use-provider-manifest";
import { PROVIDER_UI_LIST, type ProviderId } from "@/lib/provider-ui";
import { isProvidersSection } from "@/lib/provider-links";

export { providerTabHref } from "@/lib/provider-links";

export interface ProviderTab {
  /** Value of the `?provider=` query parameter that selects this tab. */
  id: string;
  label: string;
  /** The tab's body. Only the selected tab is mounted, so only it loads and polls. */
  Panel: ComponentType;
}

/** Codex also offers the device sign-in on this machine when the Provider Registry declares it (ADR 0163). */
function panelFor(id: ProviderId): ComponentType {
  if (id !== "codex") {
    return function ProviderPanel() {
      return <ProviderAccountsPanel provider={id} />;
    };
  }
  return function CodexProviderPanel() {
    const manifest = useProviderManifest();
    const capability = manifest?.find((entry) => entry.id === "codex")?.device_signin;
    return (
      <div className="space-y-6">
        <ProviderAccountsPanel provider="codex" />
        {capability !== false && <DeviceSignInsSection />}
      </div>
    );
  };
}

/** The tab registry: one tab per Provider in dashboard order. Every Sign-in is held by the Factory Host, so there is no host tab. */
export const PROVIDER_TABS: readonly ProviderTab[] = PROVIDER_UI_LIST.map((entry) => ({
  id: entry.id,
  label: entry.tabLabel,
  Panel: panelFor(entry.id),
}));

/** A missing or unknown value selects the default (first) tab. */
export function resolveProviderTab(value: string | null | undefined): ProviderTab {
  return PROVIDER_TABS.find((tab) => tab.id === value) ?? PROVIDER_TABS[0];
}

export function useActiveProviderTab(): ProviderTab {
  return resolveProviderTab(useSearchParams().get("provider"));
}

function HideOnProvidersSection({ children }: { children: ReactNode }) {
  const pathname = usePathname();
  const section = useSearchParams().get("section");
  return isProvidersSection(pathname, section) ? null : <>{children}</>;
}

/** Renders its children wherever a Modal Profile applies: everywhere except the Providers section, whose Sign-ins are host-wide. */
export function ModalProfileScope({ children }: { children: ReactNode }) {
  return (
    <Suspense fallback={children}>
      <HideOnProvidersSection>{children}</HideOnProvidersSection>
    </Suspense>
  );
}
