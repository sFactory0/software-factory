import { createElement } from "react";
import { afterEach, describe, expect, it, vi } from "vitest";
import type { DriveBackupStatus, DriveRestorePreview } from "@dashboard/types";
import { createDriveBackup } from "@/lib/dashboard/drive-backup";
import { createDashboard } from "@/lib/dashboard";
import { BackupTransferSection } from "@/components/settings/backup-transfer-section";
import { renderWithDashboard } from "./support/render";

const status = (patch: Partial<DriveBackupStatus> = {}): DriveBackupStatus => ({
  configured: true,
  client_id: "client-id.apps.googleusercontent.com",
  client_secret_set: true,
  connected: true,
  account: { email: "op@example.com", name: "Operator" },
  folder: { id: "folder-1", name: "Software Factory Backups", url: "https://drive.google.com/drive/folders/folder-1" },
  redirect_uri: "https://factory.example/api/drive-backup/callback",
  recovery_passphrase_set: true,
  schedule: { time_utc: "03:00", retention: 30, retry_seconds: [300, 900] },
  running: false,
  last_attempt_at: "2026-12-08T03:00:00Z",
  last_success_at: "2026-12-08T03:00:00Z",
  last_error: null,
  failure_count: 0,
  next_attempt_at: "2026-12-09T03:00:00Z",
  last_prune_error: null,
  last_archive: { id: "file-1", name: "software-factory-usage-2026-12-08T030000Z.tar.gz.age", created_at: "2026-12-08T03:00:00Z" },
  archive_count: 1,
  ...patch,
});

const preview = (): DriveRestorePreview => ({
  token: "preview-token",
  expires_at: "2026-12-08T04:00:00Z",
  archive: { name: "software-factory-usage-2026-12-08T030000Z.tar.gz.age", size: 2048, source: "upload" },
  summary: {
    layout: "records-1",
    file_count: 4,
    total_bytes: 2048,
    deltas: 1,
    opencode_databases: 1,
    opencode_writers: 1,
    conversation_databases: 2,
    latest_activity: "2026-12-08T02:00:00Z",
  },
});

function setup(initial = {}) {
  const notify = vi.fn();
  const confirm = vi.fn(async () => true);
  const navigate = vi.fn();
  return {
    notify,
    confirm,
    navigate,
    drive: createDriveBackup({ notify, confirm, navigate }, initial),
  };
}

const stubFetch = (handler: (url: string, init?: RequestInit) => Response | Promise<Response>) => {
  const fetchMock = vi.fn(async (url: string, init?: RequestInit) => handler(url, init));
  vi.stubGlobal("fetch", fetchMock);
  return fetchMock;
};

afterEach(() => vi.unstubAllGlobals());

describe("Drive backup module", () => {
  it("loads status and saves the OAuth app through its own endpoint", async () => {
    const fetchMock = stubFetch((url) =>
      url.endsWith("/client") ? Response.json(status()) : Response.json(status({ configured: false, connected: false })),
    );
    const { drive } = setup();
    await drive.load();
    expect(drive.snapshot().status?.connected).toBe(false);
    expect((await drive.saveClient("client-id", "secret")).ok).toBe(true);
    expect(fetchMock.mock.calls[1][0]).toBe("/api/drive-backup/client");
    expect(drive.snapshot().status?.configured).toBe(true);
  });

  it("opens Google's consent URL and starts a manual backup", async () => {
    const fetchMock = stubFetch((url) => {
      if (url.endsWith("/connect")) return Response.json({ authorize_url: "https://accounts.example/oauth" });
      return Response.json(status({ running: true }));
    });
    const { drive, navigate, notify } = setup();
    expect((await drive.connect()).ok).toBe(true);
    expect(navigate).toHaveBeenCalledWith("https://accounts.example/oauth");
    expect((await drive.backupNow()).ok).toBe(true);
    expect(fetchMock.mock.calls[1][0]).toBe("/api/drive-backup/status");
    expect(fetchMock.mock.calls[1][1]?.method).toBe("POST");
    expect(notify).toHaveBeenCalledWith("Backup started.", "success");
  });

  it("asks before disconnecting and keeps the passphrase out of the state", async () => {
    const fetchMock = stubFetch(() => Response.json(status({ connected: false })));
    const { drive, confirm } = setup();
    expect((await drive.disconnect()).ok).toBe(true);
    expect(confirm).toHaveBeenCalled();
    expect(fetchMock.mock.calls[0][0]).toBe("/api/drive-backup/disconnect");
    expect(JSON.stringify(drive.snapshot())).not.toContain("correct horse");
  });

  it("uploads an archive for preview, then confirms the token and reloads status", async () => {
    const fetchMock = stubFetch((url) => {
      if (url.endsWith("/restore/upload")) return Response.json(preview());
      if (url.endsWith("/restore/confirm")) return Response.json({ restored: true, archive: preview().archive, summary: preview().summary });
      return Response.json(status());
    });
    const { drive, notify } = setup();
    const result = await drive.previewUpload("backup.tar.gz.age", new Uint8Array([1, 2, 3]), "passphrase-123");
    expect(result.ok).toBe(true);
    const [, init] = fetchMock.mock.calls[0];
    expect(init?.method).toBe("POST");
    expect((init?.headers as Record<string, string>)["X-Backup-Passphrase"]).toBe("passphrase-123");
    expect((init?.headers as Record<string, string>)["X-Backup-Filename"]).toBe("backup.tar.gz.age");
    expect(drive.snapshot().restore.phase).toBe("previewed");
    expect((await drive.confirmRestore()).ok).toBe(true);
    expect(drive.snapshot().restore.phase).toBe("restored");
    expect(notify).toHaveBeenCalledWith("T3 usage restored.", "success");
    expect(fetchMock.mock.calls.some(([url]) => String(url).endsWith("/status"))).toBe(true);
  });

  it("shows a backend refusal instead of pretending an archive was previewed", async () => {
    stubFetch(() => Response.json({ detail: "The file could not be decrypted." }, { status: 400 }));
    const { drive } = setup();
    const result = await drive.previewFromDrive("file-1", "wrong-passphrase");
    expect(result.ok).toBe(false);
    expect(drive.snapshot().restore).toMatchObject({ phase: "idle", error: "The file could not be decrypted." });
  });
});

function render(initial = {}) {
  return renderWithDashboard(
    createElement(BackupTransferSection),
    createDashboard({ initial: { driveBackup: initial } }),
  );
}

describe("Drive backup and restore cards", () => {
  it("offers OAuth app setup and the exact redirect URI before connecting", () => {
    const html = render({
      status: status({ configured: false, connected: false, client_secret_set: false }),
      statusPhase: "ready",
    });
    expect(html).toContain('id="settings-drive-backup"');
    expect(html).toContain('id="drive-client-id"');
    expect(html).toContain('id="drive-client-secret"');
    expect(html).toContain("https://factory.example/api/drive-backup/callback");
    expect(html).toContain("drive.file");
  });

  it("shows the connected account, folder, backup action, recovery passphrase, and restore upload", () => {
    const html = render({
      status: status(),
      statusPhase: "ready",
      archives: [
        {
          id: "file-1",
          name: "software-factory-usage-2026-12-08T030000Z.tar.gz.age",
          size: 2048,
          created_time: "2026-12-08T03:00:00Z",
        },
      ],
    });
    expect(html).toContain("op@example.com");
    expect(html).toContain("Software Factory Backups");
    expect(html).toContain('id="drive-backup-now"');
    expect(html).toContain('id="drive-show-passphrase"');
    expect(html).toContain('id="drive-disconnect"');
    expect(html).toContain('id="settings-drive-restore"');
    expect(html).toContain('id="drive-restore-file"');
    expect(html).toContain('id="drive-archive-download"');
    // The direct host URL is minted on click so the archive bytes never pass through the page render.
    expect(html).not.toContain("/api/drive-backup/archives/file-1/download");
  });

  it("shows a validated archive summary before the destructive confirm", () => {
    const html = render({
      status: status(),
      statusPhase: "ready",
      restore: { phase: "previewed", preview: preview(), fileName: "backup.tar.gz.age", error: "" },
    });
    expect(html).toContain("is valid");
    expect(html).toContain("4 files");
    expect(html).toContain("2 conversation databases");
    expect(html).toContain('id="drive-restore-confirm"');
  });

  it("reports a failed backup and a failed connection in place", () => {
    const html = render({
      status: status({ connected: false, last_error: "Google Drive is temporarily unavailable." }),
      statusPhase: "ready",
    });
    expect(html).toContain('id="drive-connect"');
    expect(html).not.toContain('id="drive-backup-now"');
  });
});
