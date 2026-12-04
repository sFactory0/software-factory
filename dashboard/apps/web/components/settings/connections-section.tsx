import Link from "next/link";
import { CloudflareTunnelCard } from "@/components/settings/cloudflare-tunnel-card";
import { ConfigStoreCard } from "@/components/settings/config-store-card";
import { GitHubAccessCard } from "@/components/settings/github-access-card";
import { ModalProfilesCard } from "@/components/settings/modal-profiles-card";
import { ResourcePlaneCard } from "@/components/settings/resource-plane-card";
import { StagingKeyCard } from "@/components/settings/staging-key-card";
import { CONNECTIONS_SECTION_ID, SettingsSection } from "@/components/settings/section-nav";

/**
 * Connections: saved credentials for external services (ADR 0130, decision 14). Modal Profiles, GitHub access, the
 * Cloudflare tunnel, the configuration store, the Staging Key, and the Resource Plane live here; Provider Sign-ins stay on Providers.
 */
export function ConnectionsSection() {
  return (
    <SettingsSection
      id={CONNECTIONS_SECTION_ID}
      title="Connections"
      groupLabel="Integrations"
      description="Credentials the factory uses for external services, such as Modal Profiles, GitHub access, the Cloudflare tunnel, the configuration store, the Staging Key, and the Resource Plane. They are never shown again after saving."
    >
      <ModalProfilesCard />
      <GitHubAccessCard />
      <CloudflareTunnelCard />
      <ConfigStoreCard />
      <StagingKeyCard />
      <ResourcePlaneCard />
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
