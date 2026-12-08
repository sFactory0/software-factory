"use client";

import { useEffect, useState } from "react";
import { Cloud, ExternalLink, KeyRound, Loader2, RefreshCw, ShieldCheck } from "lucide-react";
import { useDriveBackup } from "@/hooks/use-dashboard";
import { formatDate } from "@/lib/format";

const card = "bg-surface-soft border border-hairline rounded-2xl p-4 sm:p-6 shadow-sm space-y-3 text-sm";
const button =
  "inline-flex items-center justify-center gap-2 px-4 py-2.5 sm:py-2 rounded-lg text-sm font-semibold transition-colors disabled:opacity-50";
const input =
  "w-full rounded-lg border border-hairline bg-surface-card px-3 py-2 text-sm text-ink placeholder:text-muted focus:outline-none focus:ring-2 focus:ring-primary/40";

function CopyButton({ value, label }: { value: string; label: string }) {
  const [copied, setCopied] = useState(false);
  async function copy() {
    try {
      await navigator.clipboard.writeText(value);
      setCopied(true);
      setTimeout(() => setCopied(false), 1500);
    } catch {
      setCopied(false);
    }
  }
  return (
    <button type="button" onClick={() => void copy()} className={`${button} bg-surface-card border border-hairline text-ink hover:bg-canvas`}>
      {copied ? "Copied" : label}
    </button>
  );
}

/** One shared Google Drive connection for off-host T3 usage backups (ADR 0172). */
export function DriveBackupCard() {
  const drive = useDriveBackup();
  const status = drive.status;
  const [clientId, setClientId] = useState("");
  const [clientSecret, setClientSecret] = useState("");
  const [passphrase, setPassphrase] = useState<string | null>(null);
  const [setupOverride, setSetupOverride] = useState<boolean | null>(null);

  // While a manual or scheduled backup runs, keep the small status card current without a reload.
  useEffect(() => {
    if (!status?.running) return;
    const timer = setInterval(() => void drive.load(), 4000);
    return () => clearInterval(timer);
  }, [drive, status?.running]);

  const configured = Boolean(status?.configured);
  const showSetup = setupOverride ?? !configured;
  const connected = Boolean(status?.connected);
  const canConnect = configured && !connected && !drive.busy;

  if (drive.statusPhase === "unavailable") {
    return (
      <div id="settings-drive-backup" className={card}>
        <h4 className="text-base font-semibold text-ink">Google Drive backup</h4>
        <p role="alert" className="text-xs text-error">
          The Factory Backend did not answer the backup status request. Reload the page to try again.
        </p>
      </div>
    );
  }

  return (
    <div id="settings-drive-backup" className={card}>
      <div className="flex flex-wrap items-start justify-between gap-2">
        <div>
          <h4 className="text-base font-semibold text-ink">Google Drive backup</h4>
          <p className="text-xs sm:text-sm text-muted">
            A complete, age-encrypted T3 usage snapshot at 03:00 UTC each day, in a dedicated{" "}
            <span className="font-medium text-ink">Software Factory Backups</span> folder. The last 30 successful
            snapshots are kept; a failed attempt never removes an older backup.
          </p>
        </div>
        {connected && (
          <span className="inline-flex items-center gap-1.5 rounded-full bg-success/15 border border-success/40 px-2.5 py-0.5 text-[11px] font-semibold text-ink">
            <ShieldCheck className="w-3.5 h-3.5" /> Connected
          </span>
        )}
      </div>

      {(showSetup || !configured) && (
        <div className="rounded-xl border border-hairline bg-surface-card p-3 space-y-2">
          <p className="text-xs text-muted">
            Create a Google Cloud OAuth client of type <span className="font-medium text-ink">Web application</span>,
            add this exact redirect URI, then paste its client ID and secret. Only the{" "}
            <code className="text-ink">drive.file</code> scope is requested.
          </p>
          {status?.redirect_uri && (
            <div className="flex flex-wrap items-center gap-2 text-xs">
              <span className="text-muted">Authorized redirect URI</span>
              <code className="rounded bg-canvas px-2 py-1 text-ink break-all">{status.redirect_uri}</code>
              <CopyButton value={status.redirect_uri} label="Copy" />
            </div>
          )}
          <label className="block space-y-1 text-xs font-medium text-ink">
            OAuth client ID
            <input
              id="drive-client-id"
              className={input}
              value={clientId || status?.client_id || ""}
              onChange={(event) => setClientId(event.target.value)}
              placeholder="1234567890-abc.apps.googleusercontent.com"
              autoComplete="off"
            />
          </label>
          <label className="block space-y-1 text-xs font-medium text-ink">
            OAuth client secret {status?.client_secret_set && <span className="text-muted">(leave blank to keep)</span>}
            <input
              id="drive-client-secret"
              className={input}
              type="password"
              value={clientSecret}
              onChange={(event) => setClientSecret(event.target.value)}
              placeholder={status?.client_secret_set ? "Stored; enter a new secret to replace it" : "Client secret"}
              autoComplete="new-password"
            />
          </label>
          <button
            id="drive-save-client"
            type="button"
            disabled={drive.busy || !clientId.trim() || (!status?.client_secret_set && !clientSecret.trim())}
            onClick={async () => {
              const result = await drive.saveClient(clientId, clientSecret || null);
              if (result.ok) setClientSecret("");
            }}
            className={`${button} bg-primary hover:bg-primary-active text-on-primary`}
          >
            {drive.busy ? <Loader2 className="w-4 h-4 animate-spin" /> : <Cloud className="w-4 h-4" />}
            Save OAuth app
          </button>
        </div>
      )}

      {configured && !connected && (
        <div className="flex flex-col sm:flex-row gap-2.5">
          <button
            id="drive-connect"
            type="button"
            disabled={!canConnect}
            onClick={() => void drive.connect()}
            className={`${button} bg-primary hover:bg-primary-active text-on-primary`}
          >
            {drive.busy ? <Loader2 className="w-4 h-4 animate-spin" /> : <Cloud className="w-4 h-4" />}
            Connect Google Drive
          </button>
          <button
            type="button"
            onClick={() => setSetupOverride(!showSetup)}
            className={`${button} bg-surface-card border border-hairline text-ink hover:bg-canvas`}
          >
            {showSetup ? "Hide OAuth app settings" : "Edit OAuth app settings"}
          </button>
        </div>
      )}

      {connected && status && (
        <>
          <dl className="grid grid-cols-1 sm:grid-cols-2 gap-x-4 gap-y-2 text-xs sm:text-sm">
            <div>
              <dt className="text-muted">Google account</dt>
              <dd className="text-ink break-all">{status.account?.email || "Connected"}</dd>
            </div>
            <div>
              <dt className="text-muted">Backup folder</dt>
              <dd>
                {status.folder ? (
                  <a href={status.folder.url} target="_blank" rel="noreferrer" className="inline-flex items-center gap-1 text-primary hover:underline">
                    Software Factory Backups <ExternalLink className="w-3.5 h-3.5" />
                  </a>
                ) : (
                  "Not created yet"
                )}
              </dd>
            </div>
            <div>
              <dt className="text-muted">Last successful backup</dt>
              <dd className="text-ink">{status.last_success_at ? formatDate(status.last_success_at) : "None yet"}</dd>
            </div>
            <div>
              <dt className="text-muted">Next attempt</dt>
              <dd className="text-ink">{status.next_attempt_at ? formatDate(status.next_attempt_at) : "Next 03:00 UTC run"}</dd>
            </div>
          </dl>

          {status.running && (
            <p role="status" className="flex items-center gap-2 text-xs text-primary-active">
              <Loader2 className="w-3.5 h-3.5 animate-spin" /> A backup is running.
            </p>
          )}
          {status.last_error && (
            <p role="alert" className="rounded-lg bg-error/10 border border-error/30 p-2 text-xs text-error break-words">
              Last attempt failed: {status.last_error}
            </p>
          )}
          {status.last_prune_error && (
            <p role="status" className="text-xs text-muted break-words">{status.last_prune_error}</p>
          )}

          <div className="flex flex-col sm:flex-row flex-wrap gap-2.5">
            <button
              id="drive-backup-now"
              type="button"
              disabled={drive.busy || status.running}
              onClick={() => void drive.backupNow()}
              className={`${button} bg-primary hover:bg-primary-active text-on-primary`}
            >
              {status.running ? <Loader2 className="w-4 h-4 animate-spin" /> : <RefreshCw className="w-4 h-4" />}
              {status.running ? "Backing up…" : "Back up now"}
            </button>
            <button
              id="drive-show-passphrase"
              type="button"
              onClick={async () => setPassphrase(await drive.showPassphrase())}
              className={`${button} bg-surface-card border border-hairline text-ink hover:bg-canvas`}
            >
              <KeyRound className="w-4 h-4" /> Show recovery passphrase
            </button>
            <button
              id="drive-disconnect"
              type="button"
              disabled={drive.busy || status.running}
              onClick={() => void drive.disconnect()}
              className={`${button} bg-surface-card border border-error/40 text-error hover:bg-error/10`}
            >
              Disconnect
            </button>
          </div>
        </>
      )}

      {passphrase && (
        <div role="status" className="rounded-xl border border-primary/30 bg-primary/5 p-3 space-y-2">
          <p className="text-xs text-muted">
            Save this passphrase outside the Factory Host, in your password manager. It is the only way to open a
            downloaded backup after the host is lost.
          </p>
          <div className="flex flex-wrap items-center gap-2">
            <code className="rounded bg-canvas px-2 py-1 text-xs text-ink break-all">{passphrase}</code>
            <CopyButton value={passphrase} label="Copy passphrase" />
            <button type="button" onClick={() => setPassphrase(null)} className="text-xs text-muted hover:text-ink">
              Hide
            </button>
          </div>
        </div>
      )}

      {drive.error && (
        <p role="alert" className="text-xs text-error break-words">{drive.error}</p>
      )}
    </div>
  );
}
