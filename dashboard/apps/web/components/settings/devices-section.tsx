"use client";

import { useState, type FormEvent } from "react";
import { Check, Link2, Loader2, MonitorSmartphone, RefreshCw, ShieldAlert, ShieldCheck, X } from "lucide-react";
import type { TrustedDevice } from "@dashboard/types";
import { useTailscale } from "@/hooks/use-tailscale";
import { useTrustedDevices } from "@/hooks/use-trusted-devices";
import { formatDate } from "@/lib/format";
import { TrustedDeviceT3LinksModal } from "@/components/modals/trusted-device-t3-links-modal";
import { primaryButton, quietButton } from "./connection-fields";
import { SettingsSection } from "./section-nav";
import { TailscaleCard } from "./tailscale-card";

const STATUS_LABEL: Record<TrustedDevice["status"], string> = {
  pending: "Waiting for confirmation",
  installing: "Installing access",
  ready: "Access installed",
  offline: "Device offline",
  mismatch: "Agent bound to another Factory",
  error: "Needs attention",
};

function AccessLine({ label, detail, granted }: { label: string; detail: string | null; granted: boolean }) {
  return (
    <li className="flex items-start gap-2 text-sm">
      {granted ? (
        <Check className="mt-0.5 h-4 w-4 shrink-0 text-success" aria-label="Granted" />
      ) : (
        <X className="mt-0.5 h-4 w-4 shrink-0 text-muted-soft" aria-label="Not granted" />
      )}
      <span className="min-w-0">
        <span className="font-medium text-ink">{label}</span>
        {detail && <span className="block break-all font-mono text-xs text-muted">{detail}</span>}
      </span>
    </li>
  );
}

function DeviceCard({
  device,
  busy,
  confirmRemove,
  onConfirmRemove,
  onAction,
  onT3Links,
}: {
  device: TrustedDevice;
  busy: string | undefined;
  confirmRemove: boolean;
  onConfirmRemove: (value: boolean) => void;
  onAction: (action: "test" | "refresh" | "remove") => void;
  onT3Links: () => void;
}) {
  const host = device.access.host && device.access.user
    ? `${device.access.user}@${device.access.host}:${device.access.port ?? 22}`
    : null;
  const pending = Boolean(busy);
  const canCheck = device.access_state === "installed" && !pending;
  const statusTone = device.status === "ready" ? "text-success" : device.status === "offline" ? "text-warning" : "text-error";

  return (
    <article aria-label={`Trusted device ${device.name}`} className="rounded-xl border border-hairline bg-surface-soft p-4 sm:p-5 space-y-4">
      <div className="flex flex-col gap-3 sm:flex-row sm:items-start sm:justify-between">
        <div className="min-w-0">
          <h4 className="flex items-center gap-2 font-semibold text-ink">
            <MonitorSmartphone className="h-4 w-4 shrink-0 text-muted" />
            <span className="break-words">{device.name}</span>
          </h4>
          <p className="text-xs text-muted break-all">
            {device.platform.os ?? "unknown OS"} · {device.platform.arch ?? "unknown arch"}
            {device.platform.server_version ? ` · T3 Code ${device.platform.server_version}` : ""}
          </p>
          {device.tailscale && (
            <p className="text-xs text-muted break-all">
              Tailscale · {device.tailscale.name ?? device.name} · {device.tailscale.addresses.join(", ") || "no address"}
            </p>
          )}
          <p role="status" className={`mt-1 text-sm font-medium ${statusTone}`}>{STATUS_LABEL[device.status]}</p>
          {device.last_checked_at && <p className="text-xs text-muted">Last checked {formatDate(device.last_checked_at)}</p>}
        </div>
        <span className="inline-flex items-center gap-1.5 rounded-full border border-hairline bg-canvas px-2.5 py-1 text-[11px] font-semibold uppercase tracking-wide text-muted">
          {device.status === "ready" ? <ShieldCheck className="h-3.5 w-3.5" /> : <ShieldAlert className="h-3.5 w-3.5" />}
          {device.access_state === "installed" ? "Installed"
            : device.access_state === "partial" ? "Partial"
            : device.access_state === "removing" ? "Removing"
            : "Pending"}
        </span>
      </div>

      <ul className="space-y-2" aria-label="Installed access">
        <AccessLine label="Factory Host SSH" detail={host ? `${host} · ssh factory-host` : null} granted={device.access.factory_host} />
        <AccessLine
          label="GitHub"
          detail={device.access.organization ? `Organization ${device.access.organization}` : "Personal access"}
          granted={device.access.github}
        />
        <AccessLine
          label="OpenShell sandboxes"
          detail={
            device.workstation?.openshell?.ready
              ? `Linux ${device.platform.arch ?? ""} · Docker ready · OpenShell CLI ready · Landlock ready`
              : device.workstation?.openshell?.reason ?? "Not ready"
          }
          granted={Boolean(device.workstation?.openshell?.ready)}
        />
      </ul>

      {device.tailscale && !device.connection && (
        <p className="text-xs text-muted">Test access also measures the Factory Backend&apos;s T3 path to this device.</p>
      )}

      {device.connection && (
        <p className="text-xs text-muted" data-device-connection={device.connection.route}>
          {device.connection.reachable ? (
            <>
              T3 answered over {device.connection.route === "direct" ? "a direct path" : device.connection.route === "relay" ? `a relay${device.connection.relay ? ` (${device.connection.relay})` : ""}` : "the Factory Host's path"}
              {device.connection.latency_ms !== null ? ` · ${device.connection.latency_ms} ms` : ""}
              {device.connection.t3_version ? ` · T3 Code ${device.connection.t3_version}` : ""}
            </>
          ) : (
            <>Connection check failed{device.connection.error ? `: ${device.connection.error}` : "."}</>
          )}
        </p>
      )}

      {device.error && (
        <p role="alert" className="rounded-lg border border-error/40 bg-error/5 p-3 text-sm text-error break-words" data-device-error={device.status}>
          {device.error}
        </p>
      )}
      {!device.error && device.last_action?.detail && (
        <p className="text-xs text-muted">{device.last_action.detail}</p>
      )}

      <div className="flex flex-col gap-2 sm:flex-row sm:flex-wrap">
        <button
          type="button"
          className={quietButton}
          disabled={!canCheck || busy === "test"}
          onClick={() => onAction("test")}
        >
          {busy === "test" ? <Loader2 className="h-4 w-4 animate-spin" /> : <ShieldCheck className="h-4 w-4" />}
          {busy === "test" ? "Checking…" : "Test access"}
        </button>
        <button
          type="button"
          className={quietButton}
          disabled={!canCheck || busy === "refresh"}
          onClick={() => onAction("refresh")}
        >
          {busy === "refresh" ? <Loader2 className="h-4 w-4 animate-spin" /> : <RefreshCw className="h-4 w-4" />}
          {busy === "refresh" ? "Refreshing…" : "Refresh access"}
        </button>
        <button
          type="button"
          className={quietButton}
          disabled={pending || device.access_state !== "installed"}
          onClick={onT3Links}
        >
          <Link2 className="h-4 w-4" />
          T3Code
        </button>
        <button
          type="button"
          className={quietButton}
          disabled={pending}
          onClick={() => onConfirmRemove(true)}
        >
          Remove installed access
        </button>
      </div>

      {confirmRemove && (
        <div role="alertdialog" aria-labelledby={`remove-title-${device.id}`} className="rounded-lg border border-warning/40 bg-warning/5 p-3 space-y-2">
          <h5 id={`remove-title-${device.id}`} className="font-medium text-ink">Remove {device.name}?</h5>
          <p className="text-sm text-muted">
            Factory deletes the SSH key and GitHub configuration it installed on the device and removes the device&apos;s
            key from the Factory Host. The GitHub Organization Connection and the device&apos;s T3 connection are not
            revoked.
          </p>
          <div className="flex flex-wrap gap-2">
            <button
              type="button"
              className={primaryButton}
              disabled={pending}
              onClick={() => {
                onConfirmRemove(false);
                onAction("remove");
              }}
            >
              {busy === "remove" && <Loader2 className="h-4 w-4 animate-spin" />}
              {busy === "remove" ? "Removing…" : "Confirm removal"}
            </button>
            <button type="button" className={quietButton} onClick={() => onConfirmRemove(false)}>
              Keep device
            </button>
          </div>
        </div>
      )}
    </article>
  );
}

/** Factory Settings → Integrations → Devices: operator-approved computers reach the Factory Host and GitHub. */
export function DevicesSection() {
  const state = useTrustedDevices();
  const [pairingUrl, setPairingUrl] = useState("");
  const [removal, setRemoval] = useState<string | null>(null);
  const [t3Device, setT3Device] = useState<TrustedDevice | null>(null);
  const tailscale = useTailscale();
  const available = state.available;
  const blocked = !available?.factory_host || !available?.github || !available?.public_origin;
  const allDevices = [...(state.pending ? [state.pending.device] : []), ...state.devices];

  function submit(event: FormEvent) {
    event.preventDefault();
    if (!pairingUrl.trim() || state.probing) return;
    void state.probe(pairingUrl);
  }

  return (
    <SettingsSection
      id="settings-trusted-devices"
      title="Devices"
      groupLabel="Integrations"
      description="Give a computer that runs T3 Code the same Factory Host SSH access as an Admin Sandbox, plus Factory-brokered GitHub access. Connect a scanned Tailscale device without a Pairing URL, install only the access you confirm, and mint a T3Code link for your own client."
    >
      <TailscaleCard
        state={tailscale}
        devices={allDevices}
        connecting={state.connecting}
        onConnect={(deviceId, user) => state.connect(deviceId, user)}
      />

      <section id="settings-trusted-devices-add" className="rounded-xl border border-hairline bg-surface-soft p-4 sm:p-5 space-y-4 scroll-mt-4">
        <div>
          <h4 className="text-base font-semibold text-ink">Add a device manually</h4>
          <p className="text-xs sm:text-sm text-muted">
            Prefer Connect on a scanned Tailscale device above; Factory creates the Pairing URL for you. This manual
            form is the fallback: on the device, open T3 Code and create a Pairing URL (24-hour, single use), then paste
            it here. Factory connects through T3, identifies the device, and checks its tools and T3 Code version
            before anything is installed.
          </p>
        </div>

        {available && !available.public_origin && (
          <p role="alert" className="rounded-lg border border-error/40 bg-error/5 p-3 text-sm text-error">
            This Factory has no public HTTPS address. Set <code>APPS_BASE_DOMAIN</code> on the Factory Host before
            installing access on another device.
          </p>
        )}
        {available && !available.factory_host && (
          <p role="alert" className="rounded-lg border border-warning/40 bg-warning/5 p-3 text-sm text-warning">
            Save and verify the Factory Host connection in Connections before installing access.
          </p>
        )}
        {available && !available.github && (
          <p role="alert" className="rounded-lg border border-warning/40 bg-warning/5 p-3 text-sm text-warning">
            Connect a GitHub Organization in Connections before installing access.
          </p>
        )}

        <form onSubmit={submit} className="space-y-2">
          <label htmlFor="settings-trusted-device-url" className="block text-sm font-semibold text-ink">
            T3 Pairing URL
          </label>
          <input
            id="settings-trusted-device-url"
            type="url"
            className="w-full bg-canvas border border-hairline focus:border-primary rounded-lg px-3 py-2.5 sm:py-2 text-base sm:text-sm text-ink font-mono focus:outline-none"
            placeholder="https://t3.example.com/pair#token=…"
            value={pairingUrl}
            spellCheck={false}
            autoComplete="off"
            onChange={(event) => setPairingUrl(event.target.value)}
          />
          <button
            type="submit"
            id="settings-trusted-device-probe"
            className={primaryButton}
            disabled={state.probing || !pairingUrl.trim()}
          >
            {state.probing && <Loader2 className="h-4 w-4 animate-spin" />}
            {state.probing ? "Connecting…" : "Connect device"}
          </button>
        </form>

        {state.pending && (
          <div className="space-y-3 rounded-lg border border-primary/30 bg-canvas p-3" data-pending-device={state.pending.device.id}>
            <div>
              <h5 className="font-semibold text-ink">{state.pending.device.name}</h5>
              <p className="text-xs text-muted break-all">
                {state.pending.device.platform.os ?? "unknown OS"} · {state.pending.device.platform.arch ?? "unknown arch"}
                {state.pending.device.platform.server_version ? ` · T3 Code ${state.pending.device.platform.server_version}` : ""}
              </p>
              {state.pending.device.tailscale && (
                <p className="text-xs text-muted break-all">
                  Tailscale · {state.pending.device.tailscale.name ?? state.pending.device.name} ·{" "}
                  {state.pending.device.tailscale.addresses.join(", ") || "no address"}
                </p>
              )}
            </div>
            <div>
              <p className="text-sm font-medium text-ink">This device will receive:</p>
              <ul className="mt-1 space-y-2">
                <AccessLine
                  label="Factory Host SSH"
                  detail={available?.host && available?.user ? `${available.user}@${available.host}:${available.port ?? 22} · ssh factory-host` : null}
                  granted={Boolean(available?.factory_host)}
                />
                <AccessLine
                  label="GitHub"
                  detail={available?.organization ? `Organization ${available.organization}` : "Personal access"}
                  granted={Boolean(available?.github)}
                />
              </ul>
            </div>
            <p className="text-xs text-muted">
              The device generates its own keys. Factory installs the GitHub Organization Connection and the confirmed
              host key in a bundle encrypted to that device&apos;s key; the device fetches short-lived GitHub tokens on
              demand, so the terminal transcript carries no reusable credential and no broad token is stored on disk.
            </p>
            <div className="flex flex-col gap-2 sm:flex-row">
              <button
                type="button"
                id="settings-trusted-device-install"
                className={primaryButton}
                disabled={blocked || Boolean(state.busy[state.pending.device.id])}
                onClick={() => {
                  const id = state.pending?.device.id;
                  if (id) void state.install(id);
                }}
              >
                {state.busy[state.pending.device.id] && <Loader2 className="h-4 w-4 animate-spin" />}
                {state.busy[state.pending.device.id] ? "Installing access…" : "Install access"}
              </button>
              <button
                type="button"
                className={quietButton}
                disabled={Boolean(state.busy[state.pending.device.id])}
                onClick={() => {
                  const id = state.pending?.device.id;
                  if (id) void state.dismiss(id);
                }}
              >
                Cancel
              </button>
            </div>
          </div>
        )}
      </section>

      {state.error && (
        <p role="alert" className="rounded-lg border border-error/40 bg-error/5 p-3 text-sm text-error break-words">
          {state.error}
        </p>
      )}

      <div className="space-y-3">
        {state.loading && !state.devices.length && <p role="status" className="text-sm text-muted">Loading Trusted Devices…</p>}
        {!state.loading && !state.devices.length && (
          <p className="text-sm text-muted">No computers have Factory-installed access yet.</p>
        )}
        {state.devices.map((device) => (
          <DeviceCard
            key={device.id}
            device={device}
            busy={state.busy[device.id]}
            confirmRemove={removal === device.id}
            onConfirmRemove={(value) => setRemoval(value ? device.id : null)}
            onAction={(action) => {
              if (removal === device.id && action !== "remove") setRemoval(null);
              void (action === "remove" ? state.remove(device.id) : action === "test" ? state.test(device.id) : state.refresh(device.id));
            }}
            onT3Links={() => setT3Device(device)}
          />
        ))}
      </div>

      <TrustedDeviceT3LinksModal
        key={t3Device?.id ?? "closed"}
        device={t3Device}
        onClose={() => setT3Device(null)}
        onToast={() => undefined}
      />
    </SettingsSection>
  );
}
