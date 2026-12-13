"use client";

import { useEffect, useRef, useState } from "react";
import { AlertTriangle, DatabaseBackup, Download, Loader2, RotateCcw, Upload } from "lucide-react";
import { useDriveBackup } from "@/hooks/use-dashboard";
import { formatBytes, formatDate } from "@/lib/format";
import { hostDirectDownload } from "@/lib/host-direct";

const card = "bg-surface-soft border border-hairline rounded-2xl p-4 sm:p-6 shadow-sm space-y-3 text-sm";
const button =
  "inline-flex items-center justify-center gap-2 px-4 py-2.5 sm:py-2 rounded-lg text-sm font-semibold transition-colors disabled:opacity-50";
const input =
  "w-full rounded-lg border border-hairline bg-surface-card px-3 py-2 text-sm text-ink placeholder:text-muted focus:outline-none focus:ring-2 focus:ring-primary/40";

function summaryLine(preview: NonNullable<ReturnType<typeof useDriveBackup>["restore"]["preview"]>) {
  const summary = preview.summary;
  const parts = [
    `${summary.file_count} file${summary.file_count === 1 ? "" : "s"}`,
    formatBytes(summary.total_bytes),
    `${summary.deltas} pending delta${summary.deltas === 1 ? "" : "s"}`,
    `${summary.conversation_databases} conversation database${summary.conversation_databases === 1 ? "" : "s"}`,
  ];
  if (summary.latest_activity) parts.push(`latest activity ${formatDate(summary.latest_activity)}`);
  return parts.join(" · ");
}

/** Reviewed replacement of the T3 usage store from a Drive archive or an uploaded file (ADR 0172). */
export function RestoreUsageCard() {
  const drive = useDriveBackup();
  const status = drive.status;
  const fileInput = useRef<HTMLInputElement>(null);
  const [file, setFile] = useState<File | null>(null);
  const [archiveId, setArchiveId] = useState("");
  const [passphrase, setPassphrase] = useState("");
  const [showPassphrase, setShowPassphrase] = useState(false);

  const loadArchives = drive.loadArchives;
  useEffect(() => {
    if (status?.connected) void loadArchives();
  }, [loadArchives, status?.connected]);

  const selectedArchiveId = archiveId || drive.archives[0]?.id || "";
  const restore = drive.restore;
  const previewing = restore.phase === "previewing";
  const previewed = restore.phase === "previewed" || restore.phase === "restoring";
  const restored = restore.phase === "restored";
  const canPreview = Boolean(passphrase) && Boolean(file || selectedArchiveId) && !previewing && !previewed;

  async function preview() {
    if (file) {
      const bytes = new Uint8Array(await file.arrayBuffer());
      await drive.previewUpload(file.name, bytes, passphrase);
    } else if (selectedArchiveId) {
      await drive.previewFromDrive(selectedArchiveId, passphrase);
    }
  }

  return (
    <div id="settings-drive-restore" className={card}>
      <div>
        <h4 className="text-base font-semibold text-ink">Restore T3 usage</h4>
        <p className="text-xs sm:text-sm text-muted">
          Choose an archive from Google Drive or upload one downloaded earlier. The Factory validates and shows a
          summary first; nothing is replaced until you confirm. Usage uploads pause from the preview until you confirm
          or cancel.
        </p>
      </div>

      {!restored && (
        <>
          {status?.connected && (
            <label className="block space-y-1 text-xs font-medium text-ink">
              Backup in Drive
              <select
                id="drive-archive-select"
                className={input}
                value={selectedArchiveId}
                disabled={previewing || previewed || drive.archivesLoading}
                onChange={(event) => {
                  setArchiveId(event.target.value);
                  setFile(null);
                  if (fileInput.current) fileInput.current.value = "";
                }}
              >
                <option value="">{drive.archivesLoading ? "Loading backups…" : "Choose a backup"}</option>
                {drive.archives.map((archive) => (
                  <option key={archive.id} value={archive.id}>
                    {archive.name} · {formatDate(archive.created_time)} · {formatBytes(archive.size)}
                  </option>
                ))}
              </select>
            </label>
          )}

          {status?.connected && selectedArchiveId && (
            <button
              type="button"
              id="drive-archive-download"
              onClick={() => {
                const archive = drive.archives.find((item) => item.id === selectedArchiveId);
                void hostDirectDownload(
                  `/api/drive-backup/archives/${encodeURIComponent(selectedArchiveId)}/download`,
                  archive?.name || "usage-backup.tar.gz.age",
                ).catch((err) => window.alert(err instanceof Error ? err.message : "Download failed."));
              }}
              className="inline-flex w-fit items-center gap-1.5 text-xs font-semibold text-primary hover:underline"
            >
              <Download className="w-3.5 h-3.5" /> Download selected archive
            </button>
          )}

          <label className="block space-y-1 text-xs font-medium text-ink">
            {status?.connected ? "Or upload an archive" : "Upload a backup archive"}
            <input
              ref={fileInput}
              id="drive-restore-file"
              type="file"
              accept=".age,.gz,.tar.gz,application/octet-stream"
              disabled={previewing || previewed}
              onChange={(event) => {
                const chosen = event.target.files?.[0] ?? null;
                setFile(chosen);
                if (chosen) setArchiveId("");
              }}
              className="block w-full text-xs sm:text-sm text-muted file:mr-3 file:rounded-lg file:border file:border-hairline file:bg-surface-card file:px-3 file:py-2 file:text-sm file:font-semibold file:text-ink"
            />
          </label>

          <label className="block space-y-1 text-xs font-medium text-ink">
            Recovery passphrase
            <div className="flex gap-2">
              <input
                id="drive-restore-passphrase"
                className={input}
                type={showPassphrase ? "text" : "password"}
                value={passphrase}
                disabled={previewing || previewed}
                onChange={(event) => setPassphrase(event.target.value)}
                placeholder="The passphrase you saved outside the host"
                autoComplete="off"
              />
              <button
                type="button"
                onClick={() => setShowPassphrase((value) => !value)}
                className={`${button} shrink-0 bg-surface-card border border-hairline text-ink hover:bg-canvas`}
              >
                {showPassphrase ? "Hide" : "Show"}
              </button>
            </div>
          </label>

          {restore.error && (
            <p role="alert" className="rounded-lg bg-error/10 border border-error/30 p-2 text-xs text-error break-words">
              {restore.error}
            </p>
          )}

          {!restored && (
            <div className="flex flex-col sm:flex-row gap-2.5">
              <button
                id="drive-restore-preview"
                type="button"
                disabled={!canPreview}
                onClick={() => void preview()}
                className={`${button} bg-primary hover:bg-primary-active text-on-primary`}
              >
                {previewing ? <Loader2 className="w-4 h-4 animate-spin" /> : <DatabaseBackup className="w-4 h-4" />}
                {previewing ? "Validating…" : "Preview restore"}
              </button>
              {previewed && (
                <button
                  type="button"
                  onClick={() => void drive.cancelRestore()}
                  className={`${button} bg-surface-card border border-hairline text-ink hover:bg-canvas`}
                >
                  Cancel
                </button>
              )}
            </div>
          )}
        </>
      )}

      {previewed && restore.preview && (
        <div className="rounded-xl border border-primary/30 bg-primary/5 p-3 space-y-2">
          <p className="flex items-start gap-2 text-xs text-ink">
            <AlertTriangle className="w-4 h-4 shrink-0 text-primary-active" />
            <span>
              <span className="font-semibold">{restore.fileName}</span> is valid. Restoring replaces the current T3
              usage store with this snapshot.
            </span>
          </p>
          <p className="text-xs text-muted">{summaryLine(restore.preview)}</p>
          <div className="flex flex-col sm:flex-row gap-2.5">
            <button
              id="drive-restore-confirm"
              type="button"
              disabled={restore.phase === "restoring"}
              onClick={() => void drive.confirmRestore()}
              className={`${button} bg-primary hover:bg-primary-active text-on-primary`}
            >
              {restore.phase === "restoring" ? <Loader2 className="w-4 h-4 animate-spin" /> : <Upload className="w-4 h-4" />}
              {restore.phase === "restoring" ? "Restoring…" : "Confirm restore"}
            </button>
          </div>
        </div>
      )}

      {restored && (
        <div role="status" className="rounded-xl border border-success/40 bg-success/10 p-3 space-y-2">
          <p className="text-sm font-semibold text-ink">T3 usage restored.</p>
          <button
            id="drive-restore-done"
            type="button"
            onClick={() => {
              setPassphrase("");
              setFile(null);
              setArchiveId("");
              drive.resetRestore();
            }}
            className={`${button} bg-surface-card border border-hairline text-ink hover:bg-canvas`}
          >
            <RotateCcw className="w-4 h-4" /> Done
          </button>
        </div>
      )}
    </div>
  );
}
