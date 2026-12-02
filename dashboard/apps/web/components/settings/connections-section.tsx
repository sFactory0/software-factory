import { SettingsPanel } from "./settings-visit";
import Link from "next/link";
import { CloudflareTunnelCard } from "@/components/settings/cloudflare-tunnel-card";
import { ConfigStoreCard } from "@/components/settings/config-store-card";
import { GitHubAccessCard } from "@/components/settings/github-access-card";
import { ModalProfilesCard } from "@/components/settings/modal-profiles-card";
import { ResourcePlaneCard } from "@/components/settings/resource-plane-card";
import { CONNECTIONS_SECTION_ID, SettingsSection } from "@/components/settings/section-nav";

/**
 * Connections: saved credentials for external services (ADR 0130, decision 14). Modal Profiles, GitHub access, the
 * Cloudflare tunnel, the configuration store, and the Resource Plane live here; Provider Sign-ins stay on Providers.
 */
export function ConnectionsSection({ selected }: { selected?: string }) {
  return (
    <SettingsSection
      id={CONNECTIONS_SECTION_ID}
      title="Connections"
      description="Credentials the factory uses for external services, such as Modal Profiles, GitHub access, the Cloudflare tunnel, the configuration store, and the Resource Plane. They are never shown again after saving."
    >
      {selected ? (
        <SettingsPanel selected={selected} id="settings-modal-profiles">
          <ModalProfilesCard />
        </SettingsPanel>
      ) : (
        <ModalProfilesCard />
      )}
      {selected ? (
        <SettingsPanel selected={selected} id="settings-github-access">
          <GitHubAccessCard />
        </SettingsPanel>
      ) : (
        <GitHubAccessCard />
      )}
      {selected ? (
        <SettingsPanel selected={selected} id="settings-cloudflare-tunnel">
          <CloudflareTunnelCard />
        </SettingsPanel>
      ) : (
        <CloudflareTunnelCard />
      )}
      {selected ? (
        <SettingsPanel selected={selected} id="settings-config-store">
          <ConfigStoreCard />
        </SettingsPanel>
      ) : (
        <ConfigStoreCard />
      )}
      {selected ? (
        <SettingsPanel selected={selected} id="settings-resource-plane">
          <ResourcePlaneCard />
        </SettingsPanel>
      ) : (
        <ResourcePlaneCard />
      )}
      <p className="text-xs sm:text-sm text-muted">
        Provider Sign-ins (Codex, Claude, Antigravity, OpenCode) are managed on{" "}
        <Link href="/providers" className="text-primary hover:underline">
          Providers
        </Link>
        .
      </p>
    </SettingsSection>
  );
}
