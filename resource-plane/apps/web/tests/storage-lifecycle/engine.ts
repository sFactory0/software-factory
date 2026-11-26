/** Durable external-world adapter for crash/restart tests; its state outlives worker processes. */
import fs from "node:fs/promises";
import path from "node:path";
import { FileStorageIam } from "../../services/storage/_iam";
import type { StorageEngine, StorageOperation, StorageRecord } from "../../services/storage/_types";

export const testAdmin = { accessKeyId: "test-admin", secretAccessKey: "test-admin-secret" };
export class DiskEngine implements StorageEngine {
  readonly iam: FileStorageIam;
  constructor(readonly directory: string) {
    this.iam = new FileStorageIam(async () => path.join(directory, "s3.json"), async () => {}, () => testAdmin);
  }
  private file(storage: StorageRecord) { return path.join(this.directory, `${storage.bucketName}.bucket`); }
  async exists(storage: StorageRecord) {
    try { await fs.access(this.file(storage)); return true; }
    catch (error) { if ((error as NodeJS.ErrnoException).code === "ENOENT") return false; throw error; }
  }
  async owns(storage: StorageRecord) {
    if (!storage.ownershipToken) return true;
    return await fs.readFile(this.file(storage), "utf8") === storage.ownershipToken;
  }
  async create(storage: StorageOperation) { await fs.writeFile(this.file(storage), storage.ownershipToken!, { flag: "wx" }); }
  async grant(storage: StorageOperation) { await this.iam.grant(storage); }
  async removeBucket(storage: StorageOperation) { await fs.unlink(this.file(storage)); }
  async revoke(storage: StorageOperation) { await this.iam.revoke(storage); }
}
