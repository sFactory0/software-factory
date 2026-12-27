import Link from "next/link";
import { CloudflareTunnelCard } from "@/components/settings/cloudflare-tunnel-card";
import { ConfigStoreCard } from "@/components/settings/config-store-card";
import { CredentialHealthCard } from "@/components/settings/credential-health-card";
import { DockerConnectionCard } from "@/components/settings/docker-connection-card";
import { FactoryHostCard } from "@/components/settings/factory-host-card";
import { GitHubAccessCard } from "@/components/settings/github-access-card";
import { ModalAppsCard } from "@/components/settings/modal-apps-card";
import { ModalProfilesCard } from "@/components/settings/modal-profiles-card";
import { OpenCodeConnectionsCard } from "@/components/settings/opencode-connections-card";
import { ResourcePlaneCard } from "@/components/settings/resource-plane-card";
import { StagingKeyCard } from "@/components/settings/staging-key-card";
import { VercelCard } from "@/components/settings/vercel-card";
import { CONNECTIONS_SECTION_ID, SettingsSection } from "@/components/settings/section-nav";
import { PROVIDERS_SETTINGS_PATH } from "@/lib/provider-links";

/**
 * Connections: saved credentials for external services (ADR 0130, decision 14). Modal Profiles, the GitHub Organization
 * Connection, the
 * Cloudflare tunnel, the configuration store, the Staging Key, the Resource Plane, and OpenCode (Go, Exa, Context7)
 * live here with the Docker account sign-in; the other Provider Sign-ins have their own Providers section beside this one.
 */
export function ConnectionsSection() {
  return (
    <SettingsSection
      id={CONNECTIONS_SECTION_ID}
      title="Connections"
      groupLabel="Integrations"
      description="Credentials the factory uses for external services, such as Vercel deployments, Modal Profiles, Modal Apps cleanup, the GitHub Organization Connection, the Factory Host connection, the Cloudflare tunnel, the configuration store, the Staging Key, and the Resource Plane. They are never shown again after saving."
    >
      <CredentialHealthCard />
      <VercelCard />
      <OpenCodeConnectionsCard />
      <DockerConnectionCard />
      <FactoryHostCard />
      <ModalProfilesCard />
      <ModalAppsCard />
      <GitHubAccessCard />
      <CloudflareTunnelCard />
      <ConfigStoreCard />
      <StagingKeyCard />
      <ResourcePlaneCard />
      <p className="text-xs sm:text-sm text-muted">
        Provider Sign-ins (Codex, Claude, Antigravity, and OpenCode) are managed in{" "}
        <Link href={PROVIDERS_SETTINGS_PATH} className="text-primary hover:underline">
          Providers
        </Link>
        .
      </p>
    </SettingsSection>
  );
}
