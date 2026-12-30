"use client";

import { useMemo } from "react";
import type { SandboxCost, SandboxSummary } from "@dashboard/types";
import { Camera, Copy, FileText, Link2, Power, RefreshCw } from "lucide-react";
import { useDialogs } from "@/hooks/use-dialogs";
import { useInstanceRole } from "@/components/instance-role";
import { useSearchQuery } from "@/components/search-query";
import type { SandboxProfileStatus } from "@/lib/dashboard/inventory";
import { useInventory, useModalProfile, useNotify, useT3Connect } from "@/hooks/use-dashboard";
import { T3ConnectAccountControls, T3ConnectSandboxControl } from "@/components/t3-connect-controls";
import { T3ConnectDevicesPanel } from "@/components/t3-connect-devices-panel";
import {
  FactoryCommitButton,
  FactoryCommitLastChecked,
  FactoryCommitStatus,
  FactoryCommitStatusError,
} from "@/components/factory-commit";
import { safeT3ConnectMessage } from "@/lib/t3-connect";
import { supportsSandboxContext } from "@/lib/sandbox-context";
import { supportsT3ConnectToggle, supportsT3FavoritesSync, usesDirectT3Link } from "@/lib/sandbox-t3-actions";
import { SandboxLifespan } from "@/components/sandbox-lifespan";
import { MonthlyCredits } from "@/components/monthly-credits";
import { DockerUsageCard } from "@/components/docker-usage-card";
import {
  copyToClipboard,
  formatCostBreakdown,
  formatDate,
  formatDurationCompact,
  formatTimeout,
  formatUsdCost,
  getSandboxCopyTarget,
  summarizeSandboxCosts,
} from "@/lib/format";

function SandboxCostDisplay({
  cost,
  loading,
  align = "right",
}: {
  cost: SandboxCost | undefined;
  loading: boolean;
  align?: "left" | "right";
}) {
  const breakdown = formatCostBreakdown(cost?.cost_by_resource_usd);
  const duration = formatDurationCompact(cost?.duration_seconds);
  const tooltipParts = [
    breakdown,
    duration ? `Billed runtime: ${duration}` : "",
    cost?.error ? `Error: ${cost.error}` : "",
    "Estimated Modal usage cost before workspace credits/adjustments",
  ].filter(Boolean);
  const alignClass = align === "right" ? "items-end text-right" : "items-start text-left";

  if (cost && cost.cost_usd !== null && cost.cost_usd !== undefined) {
    return (
      <div className={`flex flex-col ${alignClass}`} title={tooltipParts.join(" · ")}>
        <span className="font-mono font-semibold text-ink tabular-nums">
          {formatUsdCost(cost.cost_usd)}
        </span>
        {breakdown && (
          <span className="font-sans text-[11px] text-muted">{breakdown}</span>
        )}
      </div>
    );
  }

  if (loading && !cost) {
    return (
      <span className="font-mono text-xs text-muted animate-pulse" title="Fetching Modal usage cost...">
        ...
      </span>
    );
  }

  if (cost?.error) {
    return (
      <span className="font-sans text-xs text-muted" title={tooltipParts.join(" · ")}>
        Unavailable
      </span>
    );
  }

  if (cost && (cost.source === "sandbox_stats" || cost.source === "app_stats")) {
    return (
      <span
        className="font-sans text-xs text-muted"
        title="Modal has not recorded usage samples for this sandbox yet"
      >
        Pending
      </span>
    );
  }

  return <span className="font-mono text-xs text-muted">—</span>;
}

function isDeviceOrCloudBackend(sandbox: SandboxSummary): boolean {
  return sandbox.backend === "openshell" || sandbox.backend === "docker";
}

function snapshotUnavailableReason(sandbox: SandboxSummary): string | null {
  if (sandbox.backend === "docker") {
    return "Docker Cloud does not support filesystem snapshots";
  }
  if (sandbox.backend === "openshell") {
    return "OpenShell does not support filesystem snapshots in the initial scope";
  }
  if (!sandbox.running) {
    return "Sandbox is not running";
  }
  if (!sandbox.features?.launch_config) {
    return "Snapshot unavailable: sandbox lacks a recorded launch configuration (relaunch to enable snapshots)";
  }
  return null;
}

function sshUnavailableTitle(sandbox: SandboxSummary): string | undefined {
  if (sandbox.backend === "docker") {
    return "Docker Cloud sandboxes are reached through their T3 Code link";
  }
  if (sandbox.backend === "openshell") {
    return "OpenShell sandboxes are reached through their T3 Pairing URL";
  }
  return undefined;
}

function SandboxBackendLabel({ sandbox }: { sandbox: SandboxSummary }) {
  if (sandbox.backend === "docker") {
    return <>Docker Cloud</>;
  }
  if (sandbox.backend === "openshell") {
    return <>{sandbox.device_name || "Trusted Device"}</>;
  }
  return <>{sandbox.profile || "default"}</>;
}

function SandboxCostCell({
  sandbox,
  cost,
  loading,
}: {
  sandbox: SandboxSummary;
  cost: SandboxCost | undefined;
  loading: boolean;
}) {
  if (sandbox.backend === "openshell") {
    return <span className="font-mono text-xs text-muted">Local device</span>;
  }
  if (sandbox.backend === "docker") {
    return <span className="font-mono text-xs text-muted">Docker Cloud</span>;
  }
  return <SandboxCostDisplay cost={cost} loading={loading} />;
}

/** Docker Cloud lifetime: count down to `expires_at`, falling back to a compact end date. */
function DockerExpiry({
  createdAt,
  expiresAt,
  compact = false,
}: {
  createdAt: string | null | undefined;
  expiresAt: string | null | undefined;
  compact?: boolean;
}) {
  if (!expiresAt) return null;
  const expiry = new Date(expiresAt);
  if (Number.isNaN(expiry.getTime())) return null;
  if (createdAt) {
    const start = new Date(createdAt);
    const timeoutSecs = Math.floor((expiry.getTime() - start.getTime()) / 1000);
    if (!Number.isNaN(start.getTime()) && timeoutSecs > 0) {
      return <SandboxLifespan createdAt={createdAt} timeoutSecs={timeoutSecs} compact={compact} />;
    }
  }
  return (
    <div
      data-testid="docker-expiry"
      className={compact ? "flex items-center justify-between gap-2" : "space-y-0.5"}
    >
      <span className="text-muted">Ends</span>
      <span className="text-body tabular-nums">{formatDate(expiresAt)}</span>
    </div>
  );
}

/** The All Profiles listing's failed profiles, each with its message: a failure is never shown as absence. */
function ProfileListingNotice({ profiles }: { profiles: SandboxProfileStatus[] }) {
  const failed = profiles.filter((profile) => profile.status !== "ok");
  if (failed.length === 0) return null;
  // The `all` entry is the profile list itself, not a named profile, so it is worded apart from the count.
  const listFailed = failed.some((profile) => profile.profile === "all");
  const named = failed.filter((profile) => profile.profile !== "all");
  const count = named.length === 1 ? "1 Modal Profile" : `${named.length} Modal Profiles`;
  return (
    <div role="alert" className="rounded-xl border border-warning/40 bg-warning/5 px-4 py-3 text-xs text-ink space-y-1.5">
      {listFailed && (
        <p className="font-medium">The Modal Profile list could not be read, so sandboxes cannot be attributed.</p>
      )}
      {named.length > 0 && (
        <p className="font-medium">
          {count} could not be listed. Their sandboxes are unknown, not absent, so this list is incomplete.
        </p>
      )}
      <ul className="space-y-0.5 font-mono text-[11px]">
        {failed.map((profile) => (
          <li key={profile.profile}>
            <span className="font-semibold">{profile.profile === "all" ? "Profile list" : profile.profile}</span>{" "}
            {profile.status}
            {profile.error ? `: ${profile.error}` : ""}
          </li>
        ))}
      </ul>
    </div>
  );
}

export default function SandboxesPage() {
  const { openSnapshot, openT3Links, openSandboxContext, openT3Favorites, openHostT3Links } = useDialogs();
  const instanceRole = useInstanceRole();
  const { selected: selectedProfile, loaded: profilesLoaded } = useModalProfile();
  const {
    sandboxes,
    sandboxesRefreshing,
    sandboxProfiles,
    sandboxCosts,
    costsLoading,
    costsFetchedAt,
    factoryCommitStatus,
    factoryCommitRefreshing,
    terminateSandbox,
    refresh,
    refreshFactoryCommitStatus,
    refreshCosts,
  } = useInventory();
  const {
    view: t3Connect,
    fetchError: t3ConnectFetchError,
    busy: t3ConnectBusy,
    busyLinks: t3ConnectBusyLinks,
    startLogin,
    cancelLogin,
    disconnect,
    setSandboxLink,
    devices: t3Devices, devicesLoading, devicesError, removingDevices, deviceRemovalErrors, refreshDevices, removeDevice,
  } = useT3Connect();
  const { searchQuery } = useSearchQuery();
  const showToast = useNotify();

  const filteredSandboxes = useMemo(() => {
    const visible = sandboxes.filter((s) => s.running);
    const q = searchQuery.toLowerCase().trim();
    if (!q) return visible;
    return visible.filter(
      (s) =>
        s.id.toLowerCase().includes(q) ||
        (s.name?.toLowerCase().includes(q) ?? false) ||
        (s.app_name?.toLowerCase().includes(q) ?? false) ||
        (s.profile?.toLowerCase().includes(q) ?? false) ||
        (s.device_name?.toLowerCase().includes(q) ?? false),
    );
  }, [sandboxes, searchQuery]);
  const runningCount = filteredSandboxes.length;

  const costSummary = useMemo(
    () => summarizeSandboxCosts(filteredSandboxes.filter((sandbox) => sandbox.running && !isDeviceOrCloudBackend(sandbox)), sandboxCosts),
    [filteredSandboxes, sandboxCosts],
  );

  async function handleCopySsh(sb: (typeof sandboxes)[number]) {
    const { text, toast } = getSandboxCopyTarget(sb);
    await copyToClipboard(text);
    showToast(toast);
  }

  return (
    <div className="space-y-4">
      {profilesLoaded && <MonthlyCredits profile={selectedProfile} />}
      <DockerUsageCard />
      <T3ConnectAccountControls view={t3Connect} busy={t3ConnectBusy || t3ConnectBusyLinks.length > 0 || removingDevices.length > 0} loadError={t3ConnectFetchError} onLogin={() => void startLogin()} onCancel={() => void cancelLogin()} onDisconnect={() => void disconnect()} />
      <p className="-mt-2 px-1 text-[11px] text-muted">T3 Connect has an account-wide machine limit shared across all Modal Profiles, including testing.</p>
      <T3ConnectDevicesPanel view={t3Connect} devices={t3Devices} loading={devicesLoading} error={devicesError} busy={t3ConnectBusy || t3ConnectBusyLinks.length > 0} removing={removingDevices} removalErrors={deviceRemovalErrors} onRefresh={() => void refreshDevices()} onRemove={(device, options) => void removeDevice(device, options)} />
      <div className="bg-surface-soft border border-hairline rounded-xl px-4 py-3 flex flex-col sm:flex-row sm:items-center justify-between gap-2.5 text-xs shadow-2xs">
        <div className="flex flex-wrap items-center gap-x-3 gap-y-1">
          <span className="text-muted">
            Running:{" "}
            <span className="font-mono font-semibold text-ink">
              {runningCount}
            </span>
          </span>
          {runningCount > 0 && (
            <>
              <span className="text-hairline hidden sm:inline">|</span>
              <span className="text-muted">
                Total Accrued Cost:{" "}
                <span className="font-mono font-semibold text-ink tabular-nums">
                  {costsLoading && costSummary.totalUsd === null
                    ? "..."
                    : formatUsdCost(costSummary.totalUsd)}
                </span>
                {costSummary.knownCount > 0 && costSummary.pendingCount > 0 && (
                  <span className="ml-1 text-[11px] text-muted">
                    ({costSummary.pendingCount} pending)
                  </span>
                )}
              </span>
            </>
          )}
        </div>

        <div className="flex flex-wrap items-center justify-between sm:justify-end gap-2 text-[11px] text-muted">
          {runningCount > 0 && (
            <span className="w-full sm:w-auto">
              Est. compute/memory spend · lags a few min
              {costsFetchedAt ? ` · Updated ${formatDate(costsFetchedAt)}` : ""}
            </span>
          )}
          <div className="flex flex-wrap items-center gap-2">
            <FactoryCommitLastChecked view={factoryCommitStatus.sandboxes} />
            <FactoryCommitButton
              refreshing={factoryCommitRefreshing.sandboxes}
              onClick={() => void refreshFactoryCommitStatus("sandboxes")}
            />
            <button
              type="button"
              disabled={sandboxesRefreshing}
              onClick={() => void refresh("sandboxes")}
              className="inline-flex items-center gap-1.5 px-2.5 py-1.5 sm:py-1 rounded-lg bg-canvas hover:bg-surface-card border border-hairline text-xs font-medium text-ink transition-colors disabled:opacity-50"
            >
              <RefreshCw className={`w-3 h-3 ${sandboxesRefreshing ? "animate-spin text-primary" : ""}`} />
              <span>{sandboxesRefreshing ? "Refreshing..." : "Refresh Sandboxes"}</span>
            </button>
            {runningCount > 0 && (
              <button
                type="button"
                disabled={costsLoading}
                onClick={() => void refreshCosts()}
                className="inline-flex items-center gap-1.5 px-2.5 py-1.5 sm:py-1 rounded-lg bg-canvas hover:bg-surface-card border border-hairline text-xs font-medium text-ink transition-colors disabled:opacity-50"
              >
                <RefreshCw className={`w-3 h-3 ${costsLoading ? "animate-spin text-primary" : ""}`} />
                <span>Refresh Costs</span>
              </button>
            )}
          </div>
        </div>
      </div>
      <FactoryCommitStatusError view={factoryCommitStatus.sandboxes} />
      {selectedProfile === "all" && <ProfileListingNotice profiles={sandboxProfiles} />}

      <div className="md:hidden space-y-3">
        {filteredSandboxes.map((sb) => (
          <div
            key={sb.id}
            className="bg-surface-soft border border-hairline rounded-xl p-4 space-y-3 shadow-2xs"
          >
            <div className="flex items-center justify-between gap-2">
              <span className="inline-flex items-center px-2.5 py-0.5 rounded-full text-xs font-medium bg-success/15 text-ink border border-success/40 font-mono">
                <span className="w-1.5 h-1.5 mr-1.5 rounded-full bg-success animate-pulse" />
                RUNNING
              </span>
              <span className="inline-flex items-center px-2.5 py-1 rounded-md text-xs font-medium bg-primary/10 text-primary-active border border-primary/25 font-mono truncate max-w-[50%]">
                <SandboxBackendLabel sandbox={sb} />
              </span>
            </div>

            <div className="min-w-0">
              <div className="font-semibold text-ink text-sm truncate">
                {sb.name || "—"}
              </div>
              <div className="text-xs text-muted truncate">
                {sb.app_name || "default-app"}
              </div>
            </div>

            <div className="bg-canvas border border-hairline rounded-lg p-2.5 space-y-1.5 text-xs">
              <div className="flex items-center justify-between gap-2">
                <span className="text-muted flex-shrink-0">Sandbox ID</span>
                <div className="flex items-center gap-1.5 min-w-0 font-mono text-ink">
                  <span className="truncate">{sb.id}</span>
                  <button
                    type="button"
                    onClick={async () => {
                      await copyToClipboard(sb.id);
                      showToast("Sandbox ID copied!");
                    }}
                    title="Copy Sandbox ID"
                    className="text-muted hover:text-ink p-1 flex-shrink-0"
                  >
                    <Copy className="w-3.5 h-3.5" />
                  </button>
                </div>
              </div>
              <div className="text-body">
                <FactoryCommitStatus
                  revision={sb.software_factory_commit ?? sb.features?.software_factory_commit}
                  view={factoryCommitStatus.sandboxes}
                />
              </div>
              <div className="w-full text-body">
                {sb.running && sb.backend === "docker" && (sb.expires_at || sb.features?.expires_at) ? (
                  <DockerExpiry
                    createdAt={sb.created_at}
                    expiresAt={sb.expires_at ?? sb.features?.expires_at}
                    compact
                  />
                ) : sb.running && sb.created_at && sb.timeout_secs ? (
                  <SandboxLifespan createdAt={sb.created_at} timeoutSecs={sb.timeout_secs} compact />
                ) : (
                  <div className="flex items-center justify-between gap-2">
                    <span className="text-muted flex-shrink-0">Started</span>
                    <span className="text-right break-words">
                      {formatDate(sb.created_at)}
                      {sb.timeout_secs ? ` · ${formatTimeout(sb.timeout_secs)}` : ""}
                    </span>
                  </div>
                )}
              </div>
              <div className="flex items-start justify-between gap-2 text-body">
                <span className="text-muted flex-shrink-0">Cost</span>
                <SandboxCostCell sandbox={sb} cost={sandboxCosts[sb.id]} loading={costsLoading} />
              </div>
            </div>

            <div className="grid grid-cols-2 gap-2 pt-1">
              {supportsT3ConnectToggle(sb) && (() => {
                const link = t3Connect.links.find((item) => item.sandbox_id === sb.id);
                const desired = link?.desired ?? false;
                const connectBlocked = t3ConnectBusy || t3ConnectBusyLinks.includes(sb.id) || (!desired && t3Connect.status !== "signed_in");
                return <div className="col-span-2"><T3ConnectSandboxControl sandboxId={sb.id} status={link?.status ?? "unlinked"} desired={desired} disabled={!sb.running || connectBlocked} onChange={(enabled) => void setSandboxLink(sb.id, enabled, sb.profile)} />{(link?.status === "capacity" || link?.status === "error") && <div className="mt-1 flex items-start justify-between gap-2 text-[11px] text-warning"><span>{safeT3ConnectMessage(link.error || (link.status === "capacity" ? "Account machine limit reached. Remove an unused host or check account eligibility." : "Connect link failed."))}</span><button type="button" disabled={connectBlocked || t3Connect.status !== "signed_in"} onClick={() => void setSandboxLink(sb.id, true, sb.profile)} className="shrink-0 underline disabled:opacity-50">Retry</button></div>}</div>;
              })()}
              <button
                type="button"
                disabled={!sb.running || !sb.features?.launch_config || isDeviceOrCloudBackend(sb)}
                onClick={() => openSnapshot(sb)}
                title={snapshotUnavailableReason(sb) ?? "Capture a filesystem snapshot"}
                className="inline-flex items-center justify-center px-3 py-2 rounded-lg bg-primary/10 hover:bg-primary/20 text-primary-active border border-primary/25 text-xs font-medium transition-colors disabled:opacity-40"
              >
                <Camera className="w-3.5 h-3.5 mr-1.5" />
                Snapshot
              </button>

              <button
                type="button"
                disabled={!sb.running || isDeviceOrCloudBackend(sb)}
                onClick={() => void handleCopySsh(sb)}
                title={sshUnavailableTitle(sb)}
                className="inline-flex items-center justify-center px-3 py-2 rounded-lg bg-canvas hover:bg-surface-card text-ink border border-hairline text-xs font-medium transition-colors disabled:opacity-40"
              >
                Copy SSH
              </button>

              {usesDirectT3Link(sb) ? (
                sb.running ? (
                  <a
                    href={sb.t3_pair_url || sb.t3_url || "#"}
                    target="_blank"
                    rel="noreferrer"
                    className={`inline-flex items-center justify-center gap-1.5 px-3 py-2 rounded-lg bg-primary/10 hover:bg-primary/20 text-primary-active border border-primary/25 text-xs font-medium transition-colors ${sb.t3_pair_url || sb.t3_url ? "" : "pointer-events-none opacity-40"}`}
                  >
                    <Link2 className="w-3.5 h-3.5" />
                    <span>T3Code</span>
                  </a>
                ) : (
                  <span
                    aria-disabled="true"
                    className="inline-flex items-center justify-center gap-1.5 px-3 py-2 rounded-lg bg-primary/10 text-primary-active border border-primary/25 text-xs font-medium opacity-40 cursor-not-allowed"
                  >
                    <Link2 className="w-3.5 h-3.5" />
                    <span>T3Code</span>
                  </span>
                )
              ) : (
                <button
                  type="button"
                  disabled={!sb.running}
                  onClick={() => openT3Links(sb)}
                  title="View or generate T3 Code pairing links"
                  className="inline-flex items-center justify-center gap-1.5 px-3 py-2 rounded-lg bg-primary/10 hover:bg-primary/20 text-primary-active border border-primary/25 text-xs font-medium transition-colors disabled:opacity-40"
                >
                  <Link2 className="w-3.5 h-3.5" />
                  <span>T3Code</span>
                </button>
              )}

              <button
                type="button"
                disabled={!sb.running}
                onClick={() => void terminateSandbox(sb)}
                className="inline-flex items-center justify-center px-3 py-2 rounded-lg bg-error/10 hover:bg-error/20 text-error border border-error/25 text-xs font-medium transition-colors disabled:opacity-40"
              >
                <Power className="w-3.5 h-3.5 mr-1" />
                Terminate
              </button>

              {supportsT3FavoritesSync(sb) && (
                <button
                  type="button"
                  onClick={() => openT3Favorites(sb)}
                  title="Replace saved T3Code favorites with this sandbox's list"
                  className="col-span-2 inline-flex items-center justify-center gap-1.5 px-3 py-2 rounded-lg bg-canvas hover:bg-surface-card text-ink border border-hairline text-xs font-medium transition-colors"
                >
                  Sync T3Code favorites
                </button>
              )}

              {supportsSandboxContext(sb) && (
                <button
                  type="button"
                  onClick={() => openSandboxContext(sb)}
                  title="View the Workstation Context this sandbox holds"
                  className="col-span-2 inline-flex items-center justify-center gap-1.5 px-3 py-2 rounded-lg bg-canvas hover:bg-surface-card text-ink border border-hairline text-xs font-medium transition-colors"
                >
                  <FileText className="w-3.5 h-3.5" />
                  View context
                </button>
              )}
            </div>
          </div>
        ))}

        {filteredSandboxes.length === 0 && (
          <div className="bg-surface-soft rounded-xl border border-hairline px-4 py-10 text-center text-sm text-muted">
            No matching sandboxes found in selected workspace profile.
          </div>
        )}
      </div>

      <div className="hidden md:block bg-surface-soft rounded-xl border border-hairline overflow-hidden shadow-2xs">
        <div className="overflow-x-auto">
          <table className="min-w-full divide-y divide-hairline text-left text-sm">
            <thead className="bg-surface-card/60 text-xs font-semibold text-muted uppercase tracking-wider">
              <tr>
                <th scope="col" className="px-6 py-4">
                  Status
                </th>
                <th scope="col" className="px-6 py-4">
                  Profile
                </th>
                <th scope="col" className="px-6 py-4">
                  Instance / App Name
                </th>
                <th scope="col" className="px-6 py-4">
                  Factory Commit
                </th>
                <th scope="col" className="px-6 py-4">
                  Sandbox ID
                </th>
                <th scope="col" className="px-6 py-4">
                  Lifespan
                </th>
                <th scope="col" className="px-6 py-4 text-right">
                  Cost
                </th>
                <th scope="col" className="px-6 py-4 text-right">
                  Actions
                </th>
              </tr>
            </thead>
            <tbody className="divide-y divide-hairline font-mono bg-canvas">
              {filteredSandboxes.map((sb) => (
                <tr key={sb.id} className="hover:bg-surface-soft/70 transition-colors">
                  <td className="px-6 py-4 whitespace-nowrap">
                    <span className="inline-flex items-center px-2.5 py-0.5 rounded-full text-xs font-medium bg-success/15 text-ink border border-success/40">
                      <span className="w-1.5 h-1.5 mr-1.5 rounded-full bg-success animate-pulse" />
                      RUNNING
                    </span>
                  </td>

                  <td className="px-6 py-4 whitespace-nowrap">
                    <span className="inline-flex items-center px-2.5 py-1 rounded-md text-xs font-medium bg-primary/10 text-primary-active border border-primary/25">
                      <SandboxBackendLabel sandbox={sb} />
                    </span>
                  </td>

                  <td className="px-6 py-4 whitespace-nowrap font-sans">
                    <div className="font-medium text-ink">{sb.name || "—"}</div>
                    <div className="text-xs text-muted">
                      {sb.app_name || "default-app"}
                    </div>
                  </td>

                  <td className="px-6 py-4 whitespace-nowrap">
                    <FactoryCommitStatus
                      revision={sb.software_factory_commit ?? sb.features?.software_factory_commit}
                      view={factoryCommitStatus.sandboxes}
                    />
                  </td>

                  <td className="px-6 py-4 whitespace-nowrap text-body">
                    <div className="flex items-center gap-2">
                      <span>{sb.id}</span>
                      <button
                        type="button"
                        onClick={async () => {
                          await copyToClipboard(sb.id);
                          showToast("Sandbox ID copied!");
                        }}
                        title="Copy Sandbox ID"
                        className="text-muted hover:text-ink"
                      >
                        <Copy className="w-3.5 h-3.5" />
                      </button>
                    </div>
                  </td>

                  <td className="px-6 py-4 font-sans text-xs text-body">
                    {sb.running && sb.backend === "docker" && (sb.expires_at || sb.features?.expires_at) ? (
                      <DockerExpiry createdAt={sb.created_at} expiresAt={sb.expires_at ?? sb.features?.expires_at} />
                    ) : sb.running && sb.created_at && sb.timeout_secs ? (
                      <SandboxLifespan createdAt={sb.created_at} timeoutSecs={sb.timeout_secs} />
                    ) : (
                      <>
                        <div>{formatDate(sb.created_at)}</div>
                        <div className="text-muted">{formatTimeout(sb.timeout_secs)}</div>
                      </>
                    )}
                  </td>

                  <td className="px-6 py-4 whitespace-nowrap text-right">
                    <SandboxCostCell sandbox={sb} cost={sandboxCosts[sb.id]} loading={costsLoading} />
                  </td>

                  <td className="px-6 py-4 whitespace-nowrap text-right font-sans space-x-2">
                    {supportsT3ConnectToggle(sb) && (() => {
                      const link = t3Connect.links.find((item) => item.sandbox_id === sb.id);
                      const disabled = !sb.running || t3ConnectBusy || t3ConnectBusyLinks.includes(sb.id) || (!(link?.desired ?? false) && t3Connect.status !== "signed_in");
                      return <div className="inline-flex items-center gap-1.5"><T3ConnectSandboxControl sandboxId={sb.id} status={link?.status ?? "unlinked"} desired={link?.desired ?? false} disabled={disabled} message={link?.status === "capacity" || link?.status === "error" ? link.error || (link.status === "capacity" ? "Account machine limit reached. Remove an unused host or check account eligibility." : "Connect link failed.") : null} onChange={(enabled) => void setSandboxLink(sb.id, enabled, sb.profile)} />{(link?.status === "capacity" || link?.status === "error") && <button type="button" disabled={disabled || t3Connect.status !== "signed_in"} onClick={() => void setSandboxLink(sb.id, true, sb.profile)} className="text-xs text-warning underline disabled:opacity-50">Retry</button>}</div>;
                    })()}
                    <button
                      type="button"
                      disabled={!sb.running || !sb.features?.launch_config || isDeviceOrCloudBackend(sb)}
                      onClick={() => openSnapshot(sb)}
                      title={snapshotUnavailableReason(sb) ?? "Capture a filesystem snapshot"}
                      className="inline-flex items-center px-3 py-1.5 rounded-md bg-primary/10 hover:bg-primary/20 text-primary-active border border-primary/25 text-xs font-medium transition-colors disabled:opacity-40"
                    >
                      <Camera className="w-3.5 h-3.5 mr-1" />
                      Snapshot
                    </button>

                    <button
                      type="button"
                      disabled={!sb.running || isDeviceOrCloudBackend(sb)}
                      onClick={() => void handleCopySsh(sb)}
                      title={
                        sshUnavailableTitle(sb)
                          ?? (sb.ssh_config
                            ? "Copy ~/.ssh/config snippet"
                            : "Copy SSH command")
                      }
                      className="inline-flex items-center px-2.5 py-1.5 rounded-md bg-surface-soft hover:bg-surface-card text-ink border border-hairline text-xs font-medium transition-colors disabled:opacity-40"
                    >
                      SSH
                    </button>

                    {usesDirectT3Link(sb) ? (
                      sb.running ? (
                        <a
                          href={sb.t3_pair_url || sb.t3_url || "#"}
                          target="_blank"
                          rel="noreferrer"
                          className={`inline-flex items-center px-2.5 py-1.5 rounded-md bg-primary/10 hover:bg-primary/20 text-primary-active border border-primary/25 text-xs font-medium transition-colors ${sb.t3_pair_url || sb.t3_url ? "" : "pointer-events-none opacity-40"}`}
                        >
                          T3Code
                        </a>
                      ) : (
                        <span
                          aria-disabled="true"
                          className="inline-flex items-center px-2.5 py-1.5 rounded-md bg-primary/10 text-primary-active border border-primary/25 text-xs font-medium opacity-40 cursor-not-allowed"
                        >
                          T3Code
                        </span>
                      )
                    ) : (
                      <button
                        type="button"
                        disabled={!sb.running}
                        onClick={() => openT3Links(sb)}
                        title="View or generate T3 Code pairing links"
                        className="inline-flex items-center px-2.5 py-1.5 rounded-md bg-primary/10 hover:bg-primary/20 text-primary-active border border-primary/25 text-xs font-medium transition-colors disabled:opacity-40"
                      >
                        T3Code
                      </button>
                    )}

                    {supportsT3FavoritesSync(sb) && (
                      <button
                        type="button"
                        onClick={() => openT3Favorites(sb)}
                        title="Replace saved T3Code favorites with this sandbox's list"
                        className="inline-flex items-center px-2.5 py-1.5 rounded-md bg-canvas hover:bg-surface-card text-ink border border-hairline text-xs font-medium transition-colors"
                      >
                        Sync T3Code favorites
                      </button>
                    )}

                    {supportsSandboxContext(sb) && (
                      <button
                        type="button"
                        onClick={() => openSandboxContext(sb)}
                        title="View the Workstation Context this sandbox holds"
                        className="inline-flex items-center px-2.5 py-1.5 rounded-md bg-canvas hover:bg-surface-card text-ink border border-hairline text-xs font-medium transition-colors"
                      >
                        View context
                      </button>
                    )}

                    <button
                      type="button"
                      disabled={!sb.running}
                      onClick={() => void terminateSandbox(sb)}
                      className="inline-flex items-center px-2.5 py-1.5 rounded-md bg-error/10 hover:bg-error/20 text-error border border-error/25 text-xs font-medium transition-colors disabled:opacity-40"
                    >
                      Terminate
                    </button>
                  </td>
                </tr>
              ))}

              {filteredSandboxes.length === 0 && (
                <tr>
                  <td
                    colSpan={8}
                    className="px-6 py-12 text-center text-muted font-sans"
                  >
                    No matching sandboxes found in selected workspace profile.
                  </td>
                </tr>
              )}
            </tbody>
          </table>
        </div>
      </div>

      <div className="bg-surface-soft border border-hairline rounded-xl px-4 py-4 flex flex-col sm:flex-row sm:items-center justify-between gap-3 shadow-2xs">
        <div className="min-w-0">
          <h2 className="text-sm font-semibold text-ink">Factory Host</h2>
          <p className="mt-0.5 text-xs text-muted">
            {instanceRole === "staging"
              ? "Factory Host T3 is managed by the Production Factory and is disabled in the Preview Factory."
              : "T3 Code Server for host administration. View or generate its pairing links."}
          </p>
        </div>
        {instanceRole === "staging" ? (
          <span className="inline-flex items-center justify-center gap-1.5 px-3 py-2 rounded-lg bg-surface-card border border-hairline text-xs font-medium text-muted cursor-not-allowed">
            <Link2 className="w-3.5 h-3.5" />
            <span>Disabled in staging</span>
          </span>
        ) : (
          <button
            type="button"
            onClick={openHostT3Links}
            title="View or generate Factory Host T3 Code pairing links"
            className="inline-flex items-center justify-center gap-1.5 px-3 py-2 rounded-lg bg-primary/10 hover:bg-primary/20 text-primary-active border border-primary/25 text-xs font-medium transition-colors"
          >
            <Link2 className="w-3.5 h-3.5" />
            <span>T3Code</span>
          </button>
        )}
      </div>
    </div>
  );
}
