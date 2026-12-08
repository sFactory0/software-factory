import { z } from "zod";

/** The single Google Drive connection and its last backup outcome (ADR 0172). */
export const DriveBackupStatusSchema = z.object({
  configured: z.boolean(),
  client_id: z.string().nullable(),
  client_secret_set: z.boolean(),
  connected: z.boolean(),
  account: z
    .object({ email: z.string().nullable(), name: z.string().nullable() })
    .nullable(),
  folder: z
    .object({ id: z.string(), name: z.string(), url: z.string() })
    .nullable(),
  redirect_uri: z.string(),
  recovery_passphrase_set: z.boolean(),
  schedule: z.object({
    time_utc: z.string(),
    retention: z.number(),
    retry_seconds: z.array(z.number()),
  }),
  running: z.boolean(),
  last_attempt_at: z.string().nullable(),
  last_success_at: z.string().nullable(),
  last_error: z.string().nullable(),
  failure_count: z.number(),
  next_attempt_at: z.string().nullable(),
  last_prune_error: z.string().nullable(),
  last_archive: z
    .object({ id: z.string(), name: z.string(), created_at: z.string() })
    .nullable(),
  archive_count: z.number().nullable(),
});
export type DriveBackupStatus = z.infer<typeof DriveBackupStatusSchema>;

export const DriveArchiveSchema = z.object({
  id: z.string(),
  name: z.string(),
  size: z.number(),
  created_time: z.string(),
  md5_checksum: z.string().optional(),
  parents: z.array(z.string()).optional(),
});
export type DriveArchive = z.infer<typeof DriveArchiveSchema>;

export const DriveArchivesSchema = z.object({ archives: z.array(DriveArchiveSchema) });
export type DriveArchives = z.infer<typeof DriveArchivesSchema>;

export const DriveRestoreSummarySchema = z.object({
  layout: z.string(),
  file_count: z.number(),
  total_bytes: z.number(),
  deltas: z.number(),
  opencode_databases: z.number(),
  opencode_writers: z.number(),
  conversation_databases: z.number(),
  latest_activity: z.string().nullable(),
});
export type DriveRestoreSummary = z.infer<typeof DriveRestoreSummarySchema>;

export const DriveRestorePreviewSchema = z.object({
  token: z.string(),
  expires_at: z.string(),
  archive: z.object({ name: z.string(), size: z.number(), source: z.string() }),
  summary: DriveRestoreSummarySchema,
});
export type DriveRestorePreview = z.infer<typeof DriveRestorePreviewSchema>;

export const DriveRestoreResultSchema = z.object({
  restored: z.boolean(),
  archive: z.object({ name: z.string(), size: z.number(), source: z.string() }),
  summary: DriveRestoreSummarySchema,
});
export type DriveRestoreResult = z.infer<typeof DriveRestoreResultSchema>;

export const DriveRecoveryPassphraseSchema = z.object({ passphrase: z.string() });
export type DriveRecoveryPassphrase = z.infer<typeof DriveRecoveryPassphraseSchema>;
