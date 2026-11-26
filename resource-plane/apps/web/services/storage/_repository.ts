import pg from "pg";
import { getDatabaseUrl } from "../../db/index";
import type { ObjectStorage } from "../../lib/storage-helpers";
import { publicStorage, type StorageOperation, type StorageRecord, type StorageRepository, type StorageSession } from "./_types";

const RECORD_COLUMNS = `id, project_id AS "projectId", bucket_name AS "bucketName",
  access_key_id AS "accessKeyId", secret_access_key AS "secretAccessKey", endpoint, region,
  created_at AS "createdAt", ownership_token AS "ownershipToken"`;
const OP_COLUMNS = `${RECORD_COLUMNS}, kind, stage, identity_name AS "identityName", last_error AS "lastError"`;
const LOCK_ID = 74196328;

class PostgresSession implements StorageSession {
  constructor(private client: pg.Client, private alive: () => boolean = () => true) {}

  async assertLock() {
    if (!this.alive()) throw new Error("Storage coordination connection was lost; retry the operation");
    await this.client.query("SELECT 1");
  }
  async projectExists(id: string) {
    return (await this.client.query("SELECT id FROM projects WHERE id = $1", [id])).rows.length > 0;
  }
  async getRecord(idOrBucket: string): Promise<StorageRecord | null> {
    const { rows } = await this.client.query<StorageRecord>(
      `SELECT ${RECORD_COLUMNS} FROM object_storages WHERE id::text = $1 OR bucket_name = $1`, [idOrBucket]);
    if (rows.length > 1) throw new Error("Ambiguous storage metadata; operator repair required");
    return rows[0] ?? null;
  }
  async findBucket(name: string) { return this.getRecord(name); }
  async getOperation(idOrBucket: string): Promise<StorageOperation | null> {
    const { rows } = await this.client.query<StorageOperation>(
      `SELECT ${OP_COLUMNS} FROM storage_operations WHERE id::text = $1 OR bucket_name = $1`, [idOrBucket]);
    return rows[0] ?? null;
  }
  async saveOperation(op: StorageOperation) {
    await this.client.query(`INSERT INTO storage_operations
      (id, project_id, bucket_name, access_key_id, secret_access_key, endpoint, region, created_at,
       ownership_token, kind, stage, identity_name, last_error)
      VALUES ($1,$2,$3,$4,$5,$6,$7,$8,$9,$10,$11,$12,$13)
      ON CONFLICT (id) DO UPDATE SET stage = EXCLUDED.stage, last_error = EXCLUDED.last_error, updated_at = now()`,
      [op.id, op.projectId, op.bucketName, op.accessKeyId, op.secretAccessKey, op.endpoint,
        op.region, op.createdAt, op.ownershipToken, op.kind, op.stage, op.identityName, op.lastError]);
  }
  async recordError(id: string, message: string) {
    await this.client.query("UPDATE storage_operations SET last_error=$2, updated_at=now() WHERE id=$1", [id, message]);
  }
  async completeCreate(op: StorageOperation): Promise<StorageRecord> {
    return this.transaction(async () => {
      const { rows } = await this.client.query<StorageRecord>(`INSERT INTO object_storages
        (id,project_id,bucket_name,access_key_id,secret_access_key,endpoint,region,created_at,ownership_token)
        VALUES ($1,$2,$3,$4,$5,$6,$7,$8,$9) RETURNING ${RECORD_COLUMNS}`,
        [op.id, op.projectId, op.bucketName, op.accessKeyId, op.secretAccessKey, op.endpoint, op.region, op.createdAt, op.ownershipToken]);
      await this.client.query("DELETE FROM storage_operations WHERE id=$1", [op.id]);
      return rows[0];
    });
  }
  async completeDelete(op: StorageOperation) {
    await this.transaction(async () => {
      await this.client.query("DELETE FROM object_storages WHERE id=$1 AND access_key_id=$2", [op.id, op.accessKeyId]);
      await this.client.query("DELETE FROM storage_operations WHERE id=$1", [op.id]);
    });
  }
  private async transaction<T>(run: () => Promise<T>) {
    await this.client.query("BEGIN");
    try {
      const result = await run();
      await this.client.query("COMMIT");
      return result;
    } catch (error) {
      await this.client.query("ROLLBACK").catch(() => {});
      throw error;
    }
  }
}

export class PostgresStorageRepository implements StorageRepository {
  constructor(private readonly databaseUrl = getDatabaseUrl) {}

  private async connect() {
    const client = new pg.Client({ connectionString: this.databaseUrl(), connectionTimeoutMillis: 5000 });
    await client.connect();
    return client;
  }

  async exclusive<T>(run: (session: StorageSession) => Promise<T>): Promise<T> {
    const client = await this.connect();
    let alive = true;
    // A session lock covers the WHOLE operation, including config publication and its verification.
    // Transactions only cover metadata commits; external effects remain recoverable via the journal.
    client.on("error", () => { alive = false; });
    try {
      await client.query("SET lock_timeout = '30s'");
      await client.query("SELECT pg_advisory_lock($1)", [LOCK_ID]);
      return await run(new PostgresSession(client, () => alive));
    } finally {
      await client.end().catch(() => {}); // Closing the dedicated session always releases its lock.
    }
  }

  async getRecord(idOrBucket: string) {
    return this.exclusive((session) => session.getRecord(idOrBucket));
  }
  async getOperation(idOrBucket: string) {
    return this.exclusive((session) => session.getOperation(idOrBucket));
  }
  async list(projectId: string): Promise<ObjectStorage[]> {
    const client = await this.connect();
    try {
      const { rows } = await client.query<Omit<StorageRecord, "lifecycleStatus" | "lifecycleError"> & { lifecycleStatus: string | null; lifecycleError: string | null }>(`
        SELECT s.id, s.project_id AS "projectId", s.bucket_name AS "bucketName",
          s.access_key_id AS "accessKeyId", s.secret_access_key AS "secretAccessKey", s.endpoint, s.region,
          s.created_at AS "createdAt", s.ownership_token AS "ownershipToken",
          o.kind AS "lifecycleStatus", o.last_error AS "lifecycleError"
        FROM object_storages s LEFT JOIN storage_operations o ON o.id=s.id
        WHERE s.project_id=$1 ORDER BY s.created_at DESC`, [projectId]);
      return rows.map(({ lifecycleStatus, lifecycleError, ...record }) => lifecycleStatus === "delete"
        ? { ...publicStorage(record), accessKeyId: "", secretAccessKey: "", lifecycleStatus: "deleting", lifecycleError }
        : publicStorage(record));
    } finally { await client.end().catch(() => {}); }
  }
}
