"use client";

import { useState } from "react";
import {
  Check,
  ExternalLink,
  KeyRound,
  Loader2,
  Network,
  RefreshCw,
  ScanLine,
  ShieldCheck,
  TriangleAlert,
} from "lucide-react";
import type { TailscaleDevice, TrustedDevice } from "@dashboard/types";
import { formatDate } from "@/lib/format";
import type { TailscaleState } from "@/hooks/use-tailscale";
import { primaryButton, quietButton } from "./connection-fields";
import { TailscalePolicyExample } from "./tailscale-policy-example";

const field =
  "w-full bg-canvas border border-hairline focus:border-primary rounded-lg px-3 py-2.5 sm:py-2 text-base sm:text-sm text-ink focus:outline-none";
const TAILSCALE_KEYS = "https://console.tailscale.com/admin/settings/keys";

const STATUS_LABEL: Record<TailscaleDevice["status"], string> = {
  connected: "Connected",
  ready: "Online",
  offline: "Offline",
};

function StatusDot({ status }: { status: TailscaleDevice["status"] }) {
  const tone = status === "connected" || status === "ready" ? "bg-success" : "bg-muted-soft";
  return <span aria-hidden className={`inline-block h-2 w-2 rounded-full ${tone}`} />;
}

function Field({
  id,
  label,
  help,
  value,
  onChange,
  type = "text",
  placeholder,
}: {
  id: string;
  label: string;
  help?: string;
  value: string;
  onChange: (value: string) => void;
  type?: "text" | "password";
  placeholder?: string;
}) {
  return (
    <div className="space-y-1">
      <label htmlFor={id} className="block text-sm font-semibold text-ink">{label}</label>
      {help && <p className="text-xs text-muted">{help}</p>}
      <input
        id={id}
        type={type}
        className={`${field} font-mono`}
        value={value}
        placeholder={placeholder}
        spellCheck={false}
        autoComplete={type === "password" ? "new-password" : "off"}
        onChange={(event) => onChange(event.target.value)}
      />
    </div>
  );
}

function SignInLink({ url }: { url: string }) {
  return (
    <a
      id="settings-tailscale-sign-in"
      className={primaryButton}
      href={url}
      target="_blank"
      rel="noreferrer"
    >
      <ExternalLink className="h-4 w-4" /> Sign in to Tailscale
    </a>
  );
}

function UntaggedWarning() {
  return (
    <div role="alert" className="rounded-lg border border-warning/40 bg-warning/5 p-3 text-xs text-warning">
      <p className="font-semibold">This Factory Host is signed in as your user.</p>
      <p className="mt-1">
        Tailscale treats it as one of your personal devices. If your tailnet still uses the default allow-all policy,
        that lets it reach them. Tag the device in the{" "}
        <a className="underline" href="https://console.tailscale.com/admin/machines" target="_blank" rel="noreferrer">
          Tailscale admin console
        </a>{" "}
        and apply a scoped policy so it cannot reach personal devices such as phones. See the recommended policy below.
      </p>
    </div>
  );
}

function HostStep({ state }: { state: TailscaleState }) {
  const host = state.status?.host;
  const [hostname, setHostname] = useState("software-factory");
  const [tag, setTag] = useState("");
  const [authKey, setAuthKey] = useState("");
  const busy = state.busy;

  if (!host) return null;
  if (!host.checked_at) {
    return (
      <div className="space-y-2 rounded-lg border border-hairline bg-canvas p-3" data-tailscale-host="unchecked">
        <p className="text-sm font-semibold text-ink">Join the Factory Host</p>
        <p className="text-xs text-muted">
          Factory has not checked the Factory Host&apos;s Tailscale state yet. Check it before installing or signing in.
        </p>
        <button type="button" id="settings-tailscale-check" className={primaryButton} disabled={busy !== null} onClick={() => void state.checkHost()}>
          {busy === "checking" ? <Loader2 className="h-4 w-4 animate-spin" /> : <RefreshCw className="h-4 w-4" />}
          {busy === "checking" ? "Checking…" : "Check Factory Host"}
        </button>
      </div>
    );
  }
  if (host.connected) {
    return (
      <div className="space-y-2 rounded-lg border border-success/30 bg-success/5 p-3" data-tailscale-host="connected">
        <p className="flex items-center gap-2 text-sm font-semibold text-ink">
          <Check className="h-4 w-4 text-success" /> Factory Host is on your tailnet
        </p>
        <p className="mt-1 text-xs text-muted break-all">
          {host.hostname ?? "Factory Host"} · {host.addresses.join(", ") || "no address"}
          {host.tailnet ? ` · ${host.tailnet}` : ""}
          {host.version ? ` · Tailscale ${host.version}` : ""}
        </p>
        <p className="text-xs text-muted break-all">
          {host.tags.length ? `Tags: ${host.tags.join(", ")}` : "No tailnet tag"}
          {host.key_expiry ? ` · key expires ${formatDate(host.key_expiry)}` : ""}
        </p>
        {!host.tags.length && <UntaggedWarning />}
        <button type="button" id="settings-tailscale-check" className={quietButton} disabled={busy !== null} onClick={() => void state.checkHost()}>
          {busy === "checking" ? <Loader2 className="h-4 w-4 animate-spin" /> : <RefreshCw className="h-4 w-4" />}
          Check Factory Host
        </button>
      </div>
    );
  }
  return (
    <div className="space-y-3 rounded-lg border border-hairline bg-canvas p-3" data-tailscale-host={host.installed ? "joined-no" : "missing"}>
      <div>
        <h5 className="text-sm font-semibold text-ink">Join the Factory Host</h5>
        <p className="text-xs text-muted">
          {host.installed
            ? "Sign in with your browser. Tailscale adds the Factory Host to your tailnet; Factory stores no auth key or API client."
            : "Tailscale is not installed on the Factory Host yet. Install it with Tailscale's official install script."}
        </p>
      </div>
      {host.error && <p role="alert" className="text-xs text-warning break-words">{host.error}</p>}
      {!host.installed ? (
        <button type="button" id="settings-tailscale-install" className={primaryButton} disabled={busy !== null} onClick={() => void state.installHost()}>
          {busy === "installing" ? <Loader2 className="h-4 w-4 animate-spin" /> : <Network className="h-4 w-4" />}
          {busy === "installing" ? "Installing…" : "Install Tailscale on Factory Host"}
        </button>
      ) : (
        <>
          {host.backend_state === "NeedsMachineAuth" ? (
            <div role="alert" className="space-y-2 rounded-lg border border-warning/40 bg-warning/5 p-3 text-xs text-warning">
              <p>
                Tailscale is waiting for device approval.{" "}
                <a className="underline" href="https://console.tailscale.com/admin/machines" target="_blank" rel="noreferrer">
                  Approve the Factory Host
                </a>{" "}
                in the admin console, then check again.
              </p>
              <button type="button" className={quietButton} disabled={busy !== null} onClick={() => void state.checkHost()}>
                {busy === "checking" ? <Loader2 className="h-4 w-4 animate-spin" /> : <RefreshCw className="h-4 w-4" />}
                Check host
              </button>
            </div>
          ) : host.auth_url ? (
            <div className="space-y-2">
              <SignInLink url={host.auth_url} />
              <p className="text-xs text-muted">
                Finish signing in on Tailscale&apos;s page. Then return here and check the Factory Host.
              </p>
              <button type="button" className={quietButton} disabled={busy !== null} onClick={() => void state.checkHost()}>
                {busy === "checking" ? <Loader2 className="h-4 w-4 animate-spin" /> : <RefreshCw className="h-4 w-4" />}
                Check host
              </button>
            </div>
          ) : (
            <>
              <Field
                id="settings-tailscale-hostname"
                label="Tailnet hostname"
                help="The name the Factory Host uses on your tailnet."
                value={hostname}
                onChange={setHostname}
              />
              <Field
                id="settings-tailscale-tag"
                label="Tailnet tag (recommended)"
                help="Already defined in tagOwners, for example tag:factory-host. A tagged host does not expire and is kept out of your personal devices."
                value={tag}
                placeholder="tag:factory-host"
                onChange={setTag}
              />
              <div className="flex flex-wrap gap-2">
                <button
                  type="button"
                  id="settings-tailscale-login"
                  className={primaryButton}
                  disabled={busy !== null}
                  onClick={() => void state.loginHost(hostname, tag)}
                >
                  {busy === "login" ? <Loader2 className="h-4 w-4 animate-spin" /> : <KeyRound className="h-4 w-4" />}
                  {busy === "login" ? "Starting sign-in…" : "Sign in with Tailscale"}
                </button>
                <button type="button" className={quietButton} disabled={busy !== null} onClick={() => void state.checkHost()}>
                  {busy === "checking" ? <Loader2 className="h-4 w-4 animate-spin" /> : <RefreshCw className="h-4 w-4" />}
                  Check host
                </button>
              </div>
            </>
          )}
          <details className="rounded-lg border border-hairline bg-surface-soft p-3">
            <summary className="cursor-pointer text-xs font-semibold text-ink">Advanced: use an auth key instead</summary>
            <p className="mt-2 text-xs text-muted">
              Auth keys carry their own tags. Create one at{" "}
              <a className="text-primary hover:underline" href={TAILSCALE_KEYS} target="_blank" rel="noreferrer">Tailscale → Keys</a>.
              It is used once and never stored.
            </p>
            <div className="mt-2 space-y-2">
              <Field
                id="settings-tailscale-auth-key"
                label="Auth key"
                type="password"
                value={authKey}
                placeholder="tskey-auth-…"
                onChange={setAuthKey}
              />
              <button
                type="button"
                id="settings-tailscale-join"
                className={quietButton}
                disabled={busy !== null || !authKey.trim()}
                onClick={async () => {
                  const result = await state.joinHost(authKey, hostname);
                  if (result) setAuthKey("");
                }}
              >
                {busy === "joining" ? <Loader2 className="h-4 w-4 animate-spin" /> : <Network className="h-4 w-4" />}
                {busy === "joining" ? "Joining…" : "Join tailnet"}
              </button>
            </div>
          </details>
        </>
      )}
    </div>
  );
}

function ScanStep({ state }: { state: TailscaleState }) {
  if (!state.status?.host.connected) return null;
  return (
    <div className="space-y-2">
      <div className="flex flex-col gap-2 sm:flex-row sm:items-center sm:justify-between">
        <div>
          <h5 className="text-sm font-semibold text-ink">Scan your tailnet</h5>
          <p className="text-xs text-muted">
            Factory reads the Factory Host&apos;s own netmap. Only devices your policy lets the host see are listed; listing one grants no access.
          </p>
        </div>
        <button type="button" id="settings-tailscale-scan" className={primaryButton} disabled={state.busy !== null} onClick={() => void state.scan()}>
          {state.busy === "scanning" ? <Loader2 className="h-4 w-4 animate-spin" /> : <ScanLine className="h-4 w-4" />}
          {state.busy === "scanning" ? "Scanning…" : "Scan devices"}
        </button>
      </div>
    </div>
  );
}

function suggestedUser(user: string | null): string {
  const local = (user ?? "").split("@")[0].trim();
  return /^[A-Za-z_][A-Za-z0-9._-]*$/.test(local) ? local : "";
}

export function TailscaleConnectForm({
  device,
  connecting,
  onConnect,
}: {
  device: TailscaleDevice;
  connecting: boolean;
  onConnect: (deviceId: string, user: string) => Promise<boolean>;
}) {
  const [user, setUser] = useState(() => suggestedUser(device.user));
  const connect = async () => {
    if (!user.trim()) return;
    await onConnect(device.id, user.trim());
  };
  return (
    <div className="mt-3 space-y-2 rounded-lg border border-primary/30 bg-canvas p-3">
      <div>
        <label htmlFor={`settings-tailscale-user-${device.id}`} className="block text-xs font-semibold text-ink">
          T3 Code user on {device.name}
        </label>
        <p className="text-xs text-muted">
          Factory connects over Tailscale SSH, runs <code>t3 pair</code> as this user, and uses the single-use Pairing
          URL itself over the device&apos;s Tailscale address. Then you confirm the access Factory installs.
        </p>
      </div>
      <input
        id={`settings-tailscale-user-${device.id}`}
        type="text"
        className={`${field} font-mono`}
        placeholder="owner"
        value={user}
        spellCheck={false}
        autoComplete="off"
        onChange={(event) => setUser(event.target.value)}
      />
      <button
        type="button"
        id={`settings-tailscale-authorize-${device.id}`}
        className={primaryButton}
        disabled={connecting || !user.trim()}
        onClick={() => void connect()}
      >
        {connecting ? <Loader2 className="h-4 w-4 animate-spin" /> : <ShieldCheck className="h-4 w-4" />}
        {connecting ? "Connecting…" : "Connect device"}
      </button>
      <details className="rounded-lg border border-hairline bg-surface-soft p-2">
        <summary className="cursor-pointer text-xs font-semibold text-ink">Device setup</summary>
        <p className="mt-2 text-xs text-muted">
          Tag the device <code>tag:trusted-device</code> in the Tailscale admin console. On the device, enable Tailscale
          SSH with <code>sudo tailscale set --ssh</code> and allow this Factory Host to connect as the T3 user. The T3
          Code <code>t3</code> command must be available to that user, and T3 Code must accept LAN and tailnet
          connections with <code>t3 up --lan</code> or <code>t3 serve --lan</code>.
        </p>
      </details>
    </div>
  );
}

function ScanResults({
  state,
  devices,
  connecting,
  onConnect,
}: {
  state: TailscaleState;
  devices: TrustedDevice[];
  connecting: boolean;
  onConnect: (deviceId: string, user: string) => Promise<boolean>;
}) {
  const [open, setOpen] = useState<string | null>(null);
  if (!state.scanResult) return null;
  if (!state.scanResult.devices.length) return <p className="text-sm text-muted">No devices are visible to the Factory Host yet.</p>;
  return (
    <ul className="space-y-2" aria-label="Tailscale devices">
      {state.scanResult.devices.map((device) => {
        const record = devices.find((item) =>
          item.id === device.trusted_device_id || item.tailscale?.device_id === device.id
        );
        const waiting = record && record.access_state !== "installed";
        const shown = record ? "connected" : device.status;
        return (
          <li
            key={device.id}
            id={`settings-tailscale-device-${device.id}`}
            className="rounded-lg border border-hairline bg-surface-soft p-3"
            data-tailscale-status={shown}
          >
            <div className="flex flex-col gap-2 sm:flex-row sm:items-start sm:justify-between">
              <div className="min-w-0">
                <p className="flex items-center gap-2 text-sm font-semibold text-ink">
                  <StatusDot status={shown} />
                  <span className="break-words">{device.name}</span>
                  {device.is_factory_host && (
                    <span className="rounded-full bg-primary/12 px-2 py-0.5 text-[10px] font-semibold uppercase tracking-wide text-primary-active">
                      This Factory Host
                    </span>
                  )}
                </p>
                <p className="text-xs text-muted break-all">
                  {device.os ?? "unknown OS"} · {device.addresses.join(", ") || "no address"}
                  {device.route === "direct" ? " · direct" : device.route === "relay" ? ` · relayed${device.relay ? ` via ${device.relay}` : ""}` : ""}
                </p>
                <p className="text-xs text-muted">
                  {record ? (waiting ? "Waiting for confirmation" : "Connected") : STATUS_LABEL[device.status]}
                  {device.last_seen ? ` · last seen ${formatDate(device.last_seen)}` : ""}
                  {device.expired ? " · key expired" : device.key_expiry ? ` · key expires ${formatDate(device.key_expiry)}` : ""}
                  {device.user ? ` · ${device.user}` : ""}
                  {waiting ? " · confirm it below" : ""}
                </p>
              </div>
              {!device.is_factory_host && !record && device.status === "ready" && (
                <button
                  type="button"
                  id={`settings-tailscale-connect-${device.id}`}
                  className={quietButton}
                  onClick={() => setOpen(open === device.id ? null : device.id)}
                >
                  Connect
                </button>
              )}
            </div>
            {open === device.id && (
              <TailscaleConnectForm device={device} connecting={connecting} onConnect={onConnect} />
            )}
          </li>
        );
      })}
    </ul>
  );
}

/** Factory Settings → Devices → Tailscale: sign the Factory Host in, scan its netmap, and connect a scanned device. */
export function TailscaleCard({
  state,
  devices,
  connecting,
  onConnect,
}: {
  state: TailscaleState;
  devices: TrustedDevice[];
  connecting: boolean;
  onConnect: (deviceId: string, user: string) => Promise<boolean>;
}) {
  const current = state.status;
  return (
    <section id="settings-tailscale" className="rounded-xl border border-hairline bg-surface-soft p-4 sm:p-5 space-y-4 scroll-mt-4">
      <div className="flex flex-col gap-2 sm:flex-row sm:items-start sm:justify-between">
        <div>
          <h4 className="flex items-center gap-2 text-base font-semibold text-ink">
            <Network className="h-4 w-4 text-muted" /> Tailscale network
          </h4>
          <p className="text-xs sm:text-sm text-muted">
            Use your tailnet as the private path between the Factory Host and your devices. Factory still asks you to
            confirm the T3 authorization and installed access for each device.
          </p>
        </div>
        {current && !state.loading && (
          <span className={`inline-flex items-center gap-1.5 self-start rounded-full border px-2.5 py-1 text-[11px] font-semibold uppercase tracking-wide ${current.host.connected ? "border-success/30 bg-success/5 text-success" : "border-hairline bg-canvas text-muted"}`}>
            <ShieldCheck className="h-3.5 w-3.5" /> {current.host.connected ? "Connected" : "Not connected"}
          </span>
        )}
      </div>

      {state.loading && <p role="status" className="text-sm text-muted">Loading Tailscale…</p>}

      {!state.loading && (
        <>
          <HostStep state={state} />
          <TailscalePolicyExample />

          {current?.host.connected && <ScanStep state={state} />}
          {current?.host.connected && current.scanned_at && (
            <p className="text-xs text-muted">Last scan {formatDate(current.scanned_at)}</p>
          )}
          {current?.host.connected && !state.scanResult && (
            <p className="text-sm text-muted">Scan devices to list the peers the Factory Host can see.</p>
          )}
          {current?.host.connected && (
            <ScanResults state={state} devices={devices} connecting={connecting} onConnect={onConnect} />
          )}
        </>
      )}

      {state.error && (
        <p role="alert" className="rounded-lg border border-error/40 bg-error/5 p-3 text-sm text-error break-words">
          <TriangleAlert className="mr-1 inline h-4 w-4" /> {state.error}
        </p>
      )}
    </section>
  );
}
