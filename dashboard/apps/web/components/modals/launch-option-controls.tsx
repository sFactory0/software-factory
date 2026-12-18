"use client";

import Link from "next/link";
import {
  FRESH_DIALOG_OPTIONS,
  SNAPSHOT_READONLY_OPTIONS,
  isOptionApplicable,
  launchOptionByName,
  type LaunchOptionManifestEntry,
  type LaunchOptionValues,
  type ProfileInfo,
  type SandboxLaunchConfig,
  type TrustedDevice,
} from "@dashboard/types";
import { Lock } from "lucide-react";
import { useHostConfig } from "@/hooks/use-dashboard";
import { isDockerImageRepository } from "@/lib/docker-connection";

const MODAL_ONLY_OPTIONS = new Set([
  "vm", "memory", "xfce", "xfce_port", "xfce_password", "react_native", "metro_port",
  "modal", "sops", "profile", "no_cloudflare",
]);

export function SandboxBackendSelect({
  backend,
  device,
  devices,
  onBackendChange,
  onDeviceChange,
}: {
  backend: string;
  device: string;
  devices: TrustedDevice[];
  onBackendChange: (backend: string) => void;
  onDeviceChange: (device: string) => void;
}) {
  const ready = devices.filter((item) => item.workstation.openshell.ready);
  const hostConfig = useHostConfig();
  const dockerRepository = hostConfig.settings.find((item) => item.key === "docker_image_repository");
  const dockerRepositoryMissing =
    backend === "docker" &&
    hostConfig.status === "ready" &&
    !isDockerImageRepository(dockerRepository?.value ?? "");
  return (
    <div className="space-y-3">
      <div>
        <label className="block text-xs font-medium text-muted mb-1" htmlFor="sandbox-backend">
          Sandbox Backend
        </label>
        <select
          id="sandbox-backend"
          value={backend}
          onChange={(event) => onBackendChange(event.target.value)}
          className="w-full bg-surface-soft border border-hairline rounded-lg px-3 py-2 text-base sm:text-sm text-ink focus:outline-none focus:border-primary"
        >
          <option value="modal">Modal (cloud)</option>
          <option value="openshell">OpenShell (Trusted Device)</option>
          <option value="docker">Docker Cloud (24h)</option>
        </select>
        <p className="text-[11px] text-muted mt-1">
          {backend === "openshell"
            ? "Runs the same Image Manifest on a Linux x86_64 Trusted Device using Docker."
            : backend === "docker"
              ? "Docker Cloud uses the shared environment image, expires after 24 hours, and deletes the sandbox."
              : "Runs in a Modal gVisor or VM sandbox in the cloud."}
        </p>
        {dockerRepositoryMissing && (
          <p id="docker-image-repository-notice" className="text-[11px] text-error mt-1" role="status">
            Docker Cloud needs the sandbox image in a public Docker Hub repository.{" "}
            <Link
              href="/settings?section=connections#settings-docker"
              className="text-primary hover:underline"
            >
              Publish sandbox image in Connections → Docker
            </Link>{" "}
            before launching.
          </p>
        )}
      </div>
      {backend === "openshell" && (
        <div>
          <label className="block text-xs font-medium text-muted mb-1" htmlFor="openshell-device">
            Trusted Device <span className="text-error">*</span>
          </label>
          <select
            id="openshell-device"
            value={device}
            onChange={(event) => onDeviceChange(event.target.value)}
            className="w-full bg-surface-soft border border-hairline rounded-lg px-3 py-2 text-base sm:text-sm text-ink focus:outline-none focus:border-primary"
          >
            <option value="">{devices.length === 0 ? "No Trusted Devices registered" : "Select a Trusted Device"}</option>
            {devices.map((item) => (
              <option
                key={item.id}
                value={item.id}
                disabled={!item.workstation.openshell.ready || item.access_state !== "installed"}
              >
                {item.name}
                {item.workstation.openshell.ready && item.access_state === "installed"
                  ? ""
                  : ` — ${item.workstation.openshell.reason ?? "OpenShell is not ready"}`}
              </option>
            ))}
          </select>
          {ready.length === 0 && (
            <p className="text-[11px] text-muted mt-1">
              Bring a Linux x86_64 Trusted Device online with Docker, the OpenShell CLI, and Landlock, then Test it in Factory Settings → Devices.
            </p>
          )}
        </div>
      )}
    </div>
  );
}

export function ProfileOptionSelect({
  profiles,
  value,
  onChange,
}: {
  profiles: ProfileInfo[];
  value: string;
  onChange: (profile: string) => void;
}) {
  const profileOption = launchOptionByName("profile");
  const label = profileOption?.dashboard.label || "Target Modal Profile Workspace";

  return (
    <div>
      <label className="block text-xs font-medium text-muted mb-1">{label}</label>
      <select
        value={value}
        onChange={(e) => onChange(e.target.value)}
        className="w-full bg-surface-soft border border-hairline rounded-lg px-3 py-2 text-base sm:text-sm text-ink focus:outline-none focus:border-primary"
      >
        {profiles.map((p) => (
          <option key={p.name} value={p.name}>
            {p.name}
            {p.active ? " (active)" : ""}
          </option>
        ))}
      </select>
    </div>
  );
}

/** A value Launch Option with named choices. Its first entry keeps the saved Host Default, so an unchanged launch
 * sends no value and the backend applies that default. */
function ChoiceOptionSelect({
  option,
  value,
  hostDefault,
  onChange,
}: {
  option: LaunchOptionManifestEntry;
  value: string | null;
  hostDefault: string | null;
  onChange: (next: string | null) => void;
}) {
  const hostLabel = option.choices.find((choice) => choice.value === hostDefault)?.label;
  return (
    <div className="p-3 bg-surface-soft border border-hairline rounded-xl space-y-2">
      <div className="text-xs font-medium text-ink">{option.dashboard.label}</div>
      {option.dashboard.description && (
        <div className="text-muted text-[11px]">{option.dashboard.description}</div>
      )}
      <select
        aria-label={option.dashboard.label}
        value={value ?? ""}
        onChange={(event) => onChange(event.target.value || null)}
        className="w-full bg-canvas border border-hairline rounded-lg px-3 py-2 text-base sm:text-sm text-ink focus:outline-none focus:border-primary"
      >
        <option value="">{hostLabel ? `Host Default: ${hostLabel}` : "Host Default"}</option>
        {option.choices.map((choice) => (
          <option key={choice.value} value={choice.value}>
            {choice.label}
          </option>
        ))}
      </select>
    </div>
  );
}

export function FreshDialogLaunchOptions({
  values,
  scope,
  backend = "modal",
  onChange,
}: {
  values: LaunchOptionValues;
  scope: "repo" | "all";
  backend?: string;
  onChange: (next: LaunchOptionValues) => void;
}) {
  const nonModalBackend = backend === "openshell" || backend === "docker";
  const hostConfig = useHostConfig();
  const hostSetting = (key: string | null) =>
    key ? (hostConfig.settings.find((item) => item.key === key)?.value ?? null) : null;
  const topLevel = FRESH_DIALOG_OPTIONS.filter(
    (option) =>
      option.name !== "profile" &&
      option.name !== "backend" &&
      option.name !== "backend_device" &&
      (!nonModalBackend || !MODAL_ONLY_OPTIONS.has(option.name)) &&
      (option.dashboard.backends.length === 0 || option.dashboard.backends.some((item) => item === backend)) &&
      option.dashboard.fresh_scope === scope &&
      !option.dashboard.applies_when,
  );

  if (topLevel.length === 0) return null;

  function updateSwitch(option: LaunchOptionManifestEntry, checked: boolean) {
    const next: LaunchOptionValues = { ...values, [option.name]: checked };
    for (const child of FRESH_DIALOG_OPTIONS) {
      if (child.dashboard.applies_when !== option.name) continue;
      if (checked && (next[child.name] == null || next[child.name] === "")) {
        next[child.name] = child.dashboard.fresh_default;
      }
    }
    onChange(next);
  }

  function updateNumber(option: LaunchOptionManifestEntry, raw: string) {
    const parsed = raw ? Number.parseInt(raw, 10) : null;
    onChange({
      ...values,
      [option.name]: Number.isNaN(parsed) ? null : parsed,
    });
  }

  if (scope === "repo") {
    return (
      <div className="space-y-2 pt-1">
        {topLevel.map((option) => (
          <label
            key={option.name}
            className="flex items-center gap-2 text-xs text-body cursor-pointer select-none"
          >
            <input
              type="checkbox"
              checked={Boolean(values[option.name])}
              onChange={(e) => updateSwitch(option, e.target.checked)}
              className="rounded border-hairline text-primary focus:ring-0"
            />
            <span>{option.dashboard.label}</span>
          </label>
        ))}
      </div>
    );
  }

  return (
    <div className="space-y-3">
      {topLevel.map((option) => {
        if (option.choices.length > 0) {
          const current = values[option.name];
          return (
            <ChoiceOptionSelect
              key={option.name}
              option={option}
              value={typeof current === "string" ? current : null}
              hostDefault={hostSetting(option.dashboard.host_default)}
              onChange={(next) => onChange({ ...values, [option.name]: next })}
            />
          );
        }
        const children = FRESH_DIALOG_OPTIONS.filter(
          (child) => child.dashboard.applies_when === option.name,
        );
        return (
          <div
            key={option.name}
            className="p-3 bg-surface-soft border border-hairline rounded-xl space-y-2"
          >
            <label className="flex items-center justify-between gap-3 text-xs text-ink cursor-pointer select-none">
              <div>
                <div className="font-medium">{option.dashboard.label}</div>
                {option.dashboard.description && (
                  <div className="text-muted text-[11px]">{option.dashboard.description}</div>
                )}
              </div>
              <input
                type="checkbox"
                checked={Boolean(values[option.name])}
                onChange={(e) => updateSwitch(option, e.target.checked)}
                className="rounded border-hairline text-primary focus:ring-0 flex-shrink-0"
              />
            </label>
            {children.map((child) => {
              if (!isOptionApplicable(child, values)) return null;
              const rawValue = values[child.name];
              return (
                <div key={child.name} className="pt-2 border-t border-hairline">
                  <label className="block text-[11px] font-medium text-muted mb-1">
                    {child.dashboard.label}
                  </label>
                  <input
                    type={child.value_type === "integer" ? "number" : "text"}
                    min={child.dashboard.min_value ?? undefined}
                    max={child.dashboard.max_value ?? undefined}
                    value={typeof rawValue === "boolean" ? "" : (rawValue ?? "")}
                    onChange={(e) =>
                      child.value_type === "integer"
                        ? updateNumber(child, e.target.value)
                        : onChange({ ...values, [child.name]: e.target.value || null })
                    }
                    placeholder={child.dashboard.placeholder ?? undefined}
                    className="w-full sm:w-24 bg-canvas border border-hairline rounded px-2.5 py-1.5 sm:py-1 text-base sm:text-xs text-ink"
                  />
                  {child.dashboard.description && (
                    <p className="text-[11px] text-muted mt-1">{child.dashboard.description}</p>
                  )}
                </div>
              );
            })}
          </div>
        );
      })}
    </div>
  );
}

function formatRetainedValue(
  option: LaunchOptionManifestEntry,
  config: SandboxLaunchConfig,
): string {
  const raw = (config as Record<string, unknown>)[option.name];
  if (option.dashboard.secret) {
    const configured =
      option.name === "xfce_password"
        ? Boolean(config.xfce_password_configured || raw)
        : Boolean(raw);
    return configured ? "Configured (redacted)" : "None";
  }
  if (option.kind === "switch") {
    const enabled = option.dashboard.inverted_label ? !Boolean(raw) : Boolean(raw);
    return enabled ? "Enabled" : "Disabled";
  }
  if (option.name === "memory") {
    return raw == null ? "Default" : `${raw} GB`;
  }
  return raw == null || raw === "" ? "Default" : String(raw);
}

export function SnapshotRetainedConfig({
  launchConfig,
}: {
  launchConfig: SandboxLaunchConfig;
}) {
  const entries = SNAPSHOT_READONLY_OPTIONS.filter((option) =>
    isOptionApplicable(option, launchConfig),
  ).map((option) => ({
    key: option.name,
    label: option.dashboard.label,
    value: formatRetainedValue(option, launchConfig),
  }));

  const contextEntries: Array<{ key: string; label: string; value: string }> = launchConfig.repo
    ? [
        { key: "repo", label: "Repository", value: launchConfig.repo },
        ...(launchConfig.github_branch
          ? [{ key: "github_branch", label: "Git Branch", value: launchConfig.github_branch }]
          : []),
      ]
    : [{ key: "mode", label: "Sandbox Mode", value: "Standalone" }];

  if (launchConfig.testing) {
    contextEntries.push({ key: "testing", label: "Test Org Mode", value: "Enabled" });
  }

  return (
    <div
      data-testid="snapshot-retained-config"
      className="p-3 bg-surface-soft border border-hairline rounded-xl space-y-2.5"
    >
      <div className="flex items-center justify-between gap-2">
        <span className="text-xs font-medium text-ink flex items-center gap-1.5">
          <Lock className="w-3.5 h-3.5 text-muted" />
          Retained Launch Configuration (read-only)
        </span>
      </div>
      <p className="text-[11px] text-muted">
        Inherited runtime, tooling, and source settings are fixed from when the snapshot was
        captured and cannot be changed during restore.
      </p>
      <dl className="grid grid-cols-1 sm:grid-cols-2 gap-2 text-xs">
        {[...contextEntries, ...entries].map((item) => (
          <div
            key={item.key}
            className="flex items-center justify-between gap-2 bg-canvas px-2.5 py-1.5 rounded-lg border border-hairline"
          >
            <dt className="text-muted truncate">{item.label}</dt>
            <dd className="font-mono text-ink text-right break-all">{item.value}</dd>
          </div>
        ))}
      </dl>
    </div>
  );
}
