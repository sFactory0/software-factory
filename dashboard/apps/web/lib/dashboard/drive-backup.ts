import {
  DriveArchivesSchema,
  DriveBackupStatusSchema,
  DriveRecoveryPassphraseSchema,
  DriveRestorePreviewSchema,
  DriveRestoreResultSchema,
  type DriveArchive,
  type DriveBackupStatus,
  type DriveRestorePreview,
} from "@dashboard/types";
import { extractApiError } from "@/lib/format";
import { hostDirectFetch } from "@/lib/host-direct";
import type { Confirm, Notify } from "./feedback";
import { createStore, type Observable } from "./store";

const API = "/api/drive-backup";

/** Where a restore review is: nothing chosen, an archive validated and shown, or replaced. */
export type RestorePhase = "idle" | "previewing" | "previewed" | "restoring" | "restored";

export interface DriveRestoreState {
  phase: RestorePhase;
  preview: DriveRestorePreview | null;
  fileName: string | null;
  error: string;
}

export interface DriveBackupState {
  status: DriveBackupStatus | null;
  /** `idle` before the first load, `ready` once the backend answered, `unavailable` when it did not. */
  statusPhase: "idle" | "loading" | "ready" | "unavailable";
  archives: DriveArchive[];
  archivesLoading: boolean;
  busy: boolean;
  error: string;
  restore: DriveRestoreState;
}

export type DriveOutcome = { ok: true } | { ok: false; error: string };

/**
 * The one shared Google Drive connection (ADR 0172): OAuth app settings, Connect and Disconnect,
 * manual backup, and the two-step reviewed restore. The refresh token and recovery passphrase never
 * enter this module except when the operator explicitly reveals the passphrase.
 */
export interface DriveBackup extends Observable<DriveBackupState> {
  load(): Promise<void>;
  saveClient(clientId: string, clientSecret: string | null): Promise<DriveOutcome>;
  connect(): Promise<DriveOutcome>;
  disconnect(): Promise<DriveOutcome>;
  backupNow(): Promise<DriveOutcome>;
  loadArchives(): Promise<void>;
  showPassphrase(): Promise<string | null>;
  previewFromDrive(fileId: string, passphrase: string): Promise<DriveOutcome>;
  previewUpload(fileName: string, bytes: Uint8Array, passphrase: string): Promise<DriveOutcome>;
  confirmRestore(): Promise<DriveOutcome>;
  cancelRestore(): Promise<void>;
  resetRestore(): void;
}

export interface DriveBackupDeps {
  notify: Notify;
  confirm: Confirm;
  /** Opens Google's consent screen; tests pass a fake. */
  navigate?: (url: string) => void;
}

const message = (err: unknown) => (err instanceof Error ? err.message : String(err));
const EMPTY_RESTORE: DriveRestoreState = { phase: "idle", preview: null, fileName: null, error: "" };
const json = (body: unknown): RequestInit => ({
  method: "POST",
  headers: { "Content-Type": "application/json" },
  body: JSON.stringify(body),
});

export function createDriveBackup(
  { notify, confirm, navigate = (url) => window.location.assign(url) }: DriveBackupDeps,
  initial: Partial<DriveBackupState> = {},
): DriveBackup {
  const store = createStore<DriveBackupState>({
    status: null,
    statusPhase: "idle",
    archives: [],
    archivesLoading: false,
    busy: false,
    error: "",
    restore: EMPTY_RESTORE,
    ...initial,
  });

  async function request(path: string, init: RequestInit = {}): Promise<Response> {
    const response = await fetch(`${API}${path}`, { cache: "no-store", ...init });
    if (!response.ok) throw new Error((await extractApiError(response)).message);
    return response;
  }

  async function adoptStatus(init: RequestInit): Promise<DriveBackupStatus> {
    const response = await request("/status", init);
    const status = DriveBackupStatusSchema.parse(await response.json());
    store.update((s) => ({ ...s, status, statusPhase: "ready", error: "" }));
    return status;
  }

  async function change(
    path: string,
    init: RequestInit,
    success: string,
    failure: string,
  ): Promise<DriveOutcome> {
    store.update((s) => ({ ...s, busy: true, error: "" }));
    try {
      const response = await request(path, init);
      const status = DriveBackupStatusSchema.parse(await response.json());
      store.update((s) => ({ ...s, status, statusPhase: "ready", error: "" }));
      notify(success, "success");
      return { ok: true };
    } catch (err) {
      const error = message(err);
      store.update((s) => ({ ...s, error }));
      notify(`${failure}: ${error}`, "error");
      return { ok: false, error };
    } finally {
      store.update((s) => ({ ...s, busy: false }));
    }
  }

  return {
    snapshot: store.snapshot,
    subscribe: store.subscribe,

    async load() {
      store.update((s) => ({ ...s, statusPhase: s.statusPhase === "ready" ? "ready" : "loading" }));
      try {
        const response = await request("/status");
        const status = DriveBackupStatusSchema.parse(await response.json());
        store.update((s) => ({ ...s, status, statusPhase: "ready", error: "" }));
      } catch (err) {
        console.error("Failed loading Google Drive backup status:", err);
        store.update((s) => ({ ...s, statusPhase: "unavailable" }));
      }
    },

    saveClient: (clientId, clientSecret) =>
      change(
        "/client",
        {
          method: "PUT",
          headers: { "Content-Type": "application/json" },
          body: JSON.stringify({ client_id: clientId.trim(), client_secret: clientSecret?.trim() || null }),
        },
        "Google OAuth app saved.",
        "Saving the Google OAuth app failed",
      ),

    async connect(): Promise<DriveOutcome> {
      store.update((s) => ({ ...s, busy: true, error: "" }));
      try {
        const response = await request("/connect", { method: "POST" });
        const body = (await response.json()) as { authorize_url?: string };
        if (!body.authorize_url) throw new Error("The Factory returned no Google consent URL.");
        navigate(body.authorize_url);
        return { ok: true };
      } catch (err) {
        const error = message(err);
        store.update((s) => ({ ...s, error }));
        notify(`Connecting Google Drive failed: ${error}`, "error");
        return { ok: false, error };
      } finally {
        store.update((s) => ({ ...s, busy: false }));
      }
    },

    async disconnect(): Promise<DriveOutcome> {
      const accepted = await confirm({
        title: "Disconnect Google Drive?",
        message: "Future daily backups stop. The archives already in Software Factory Backups stay in Drive.",
        confirmLabel: "Disconnect",
        destructive: true,
      });
      if (!accepted) return { ok: false, error: "Cancelled." };
      return change("/disconnect", { method: "POST" }, "Google Drive disconnected.", "Disconnecting Google Drive failed");
    },

    async backupNow(): Promise<DriveOutcome> {
      store.update((s) => ({ ...s, busy: true, error: "" }));
      try {
        await adoptStatus({ method: "POST" });
        notify("Backup started.", "success");
        return { ok: true };
      } catch (err) {
        const error = message(err);
        store.update((s) => ({ ...s, error }));
        notify(`Starting the backup failed: ${error}`, "error");
        return { ok: false, error };
      } finally {
        store.update((s) => ({ ...s, busy: false }));
      }
    },

    async loadArchives() {
      store.update((s) => ({ ...s, archivesLoading: true }));
      try {
        const response = await request("/archives");
        const { archives } = DriveArchivesSchema.parse(await response.json());
        store.update((s) => ({ ...s, archives, archivesLoading: false }));
      } catch (err) {
        store.update((s) => ({ ...s, archivesLoading: false, error: message(err) }));
      }
    },

    async showPassphrase() {
      try {
        const response = await request("/recovery-passphrase", { method: "POST" });
        return DriveRecoveryPassphraseSchema.parse(await response.json()).passphrase;
      } catch (err) {
        notify(`Showing the recovery passphrase failed: ${message(err)}`, "error");
        return null;
      }
    },

    async previewFromDrive(fileId, passphrase) {
      return preview(
        "/restore/preview",
        {
          method: "POST",
          headers: { "Content-Type": "application/json" },
          body: JSON.stringify({ file_id: fileId, passphrase }),
        },
      );
    },

    async previewUpload(fileName, bytes, passphrase) {
      return preview(
        "/restore/upload",
        {
          method: "POST",
          headers: {
            "Content-Type": "application/octet-stream",
            "X-Backup-Passphrase": passphrase,
            "X-Backup-Filename": fileName,
          },
          body: bytes as BodyInit,
        },
        fileName,
      );
    },

    async confirmRestore(): Promise<DriveOutcome> {
      const token = store.snapshot().restore.preview?.token;
      if (!token) return { ok: false, error: "No restore preview is open." };
      const accepted = await confirm({
        title: "Replace T3 usage with this backup?",
        message:
          "Usage uploads pause while the current store is replaced. If the archive is invalid, the current data stays untouched.",
        confirmLabel: "Restore backup",
        destructive: true,
      });
      if (!accepted) return { ok: false, error: "Cancelled." };
      store.update((s) => ({ ...s, restore: { ...s.restore, phase: "restoring", error: "" } }));
      try {
        const response = await request("/restore/confirm", json({ token }));
        DriveRestoreResultSchema.parse(await response.json());
        store.update((s) => ({ ...s, restore: { ...s.restore, phase: "restored" } }));
        notify("T3 usage restored.", "success");
        await this.load();
        return { ok: true };
      } catch (err) {
        const error = message(err);
        store.update((s) => ({ ...s, restore: { ...s.restore, phase: "previewed", error } }));
        notify(`Restoring T3 usage failed: ${error}`, "error");
        return { ok: false, error };
      }
    },

    async cancelRestore() {
      const token = store.snapshot().restore.preview?.token;
      if (token) {
        try {
          await request("/restore/cancel", json({ token }));
        } catch (err) {
          notify(`Cancel restore failed: ${message(err)}`, "error");
        }
      }
      store.update((s) => ({ ...s, restore: EMPTY_RESTORE }));
    },

    resetRestore() {
      store.update((s) => ({ ...s, restore: EMPTY_RESTORE }));
    },
  };

  async function preview(path: string, init: RequestInit, fileName?: string): Promise<DriveOutcome> {
    store.update((s) => ({ ...s, restore: { ...EMPTY_RESTORE, phase: "previewing", fileName: fileName ?? null } }));
    try {
      // An uploaded archive is bulk traffic: send its bytes straight to the Factory Host.
      const response = path === "/restore/upload"
        ? await hostDirectFetch(`${API}${path}`, init)
        : await request(path, init);
      if (!response.ok) throw new Error((await extractApiError(response)).message);
      const preview = DriveRestorePreviewSchema.parse(await response.json());
      store.update((s) => ({ ...s, restore: { phase: "previewed", preview, fileName: fileName ?? preview.archive.name, error: "" } }));
      return { ok: true };
    } catch (err) {
      const error = message(err);
      store.update((s) => ({ ...s, restore: { ...EMPTY_RESTORE, error } }));
      return { ok: false, error };
    }
  }
}
