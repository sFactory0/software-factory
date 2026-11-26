import crypto from "node:crypto";
import { validateBucketName } from "../../lib/storage-helpers";
import type { ObjectStorage, StorageCredentials } from "../../lib/storage-helpers";
import { publicStorage, type CreateStorageInput, type StorageEngine, type StorageOperation, type StorageRepository, type StorageSession } from "./_types";

export class StorageLifecycle {
  constructor(private readonly repository: StorageRepository, private readonly engine: StorageEngine) {}

  async create(input: CreateStorageInput): Promise<ObjectStorage> {
    const validation = validateBucketName(input.bucketName);
    if (!validation.valid) throw new Error(validation.error);
    const bucketName = input.bucketName.trim();
    return this.repository.exclusive(async (session) => {
      if (!await session.projectExists(input.projectId)) {
        throw new Error(`Project with ID ${input.projectId} does not exist`);
      }
      if (await session.findBucket(bucketName)) throw new Error(`Bucket "${bucketName}" already exists`);
      let operation = await session.getOperation(bucketName);
      if (operation && (operation.kind !== "create" || operation.projectId !== input.projectId ||
          operation.endpoint !== input.endpoint || operation.region !== input.region)) {
        throw new Error(`Bucket "${bucketName}" is reserved by another storage operation`);
      }
      if (!operation) {
        const id = crypto.randomUUID();
        operation = {
          ...input, bucketName, id, ownershipToken: id, createdAt: new Date(),
          accessKeyId: `AKIA${crypto.randomBytes(8).toString("hex").toUpperCase()}`,
          secretAccessKey: crypto.randomBytes(20).toString("hex"),
          identityName: `factory_storage_${id}`, kind: "create", stage: "reserved", lastError: null,
        };
        // A known collision has no external effects and needs no recovery reservation.
        if (await this.engine.exists(operation)) throw new Error(`Bucket "${bucketName}" already exists`);
        await session.assertLock();
        // A durable reservation precedes every external effect, including credential publication.
        await session.saveOperation(operation);
      }
      try {
        if (operation.stage === "reserved" || operation.stage === "creating_bucket") {
          const exists = await this.engine.exists(operation);
          await session.assertLock();
          if (exists) {
            if (operation.stage === "reserved") throw new Error(`Bucket "${bucketName}" already exists`);
            if (!await this.engine.owns(operation)) throw this.uncertainOwnership(operation);
          } else {
            operation = await this.advance(session, operation, "creating_bucket");
            await this.engine.create(operation, () => session.assertLock());
          }
          operation = await this.advance(session, operation, "bucket_created");
        }
        if (operation.stage !== "bucket_created") throw new Error("Invalid storage creation checkpoint");
        if (!await this.engine.exists(operation) || !await this.engine.owns(operation)) {
          throw this.uncertainOwnership(operation);
        }
        await session.assertLock();
        await this.engine.grant(operation, () => session.assertLock());
        await session.assertLock();
        return publicStorage(await session.completeCreate(operation));
      } catch (error) {
        return this.failed(session, operation, error);
      }
    });
  }

  async delete(id: string): Promise<boolean> {
    return this.repository.exclusive(async (session) => {
      let operation = await session.getOperation(id);
      const record = await session.getRecord(id);
      if (!record && !operation) return false;
      if (operation && operation.kind !== "delete") throw new Error("Storage creation is still incomplete");
      if (!operation) {
        operation = { ...record!, kind: "delete", stage: "deleting_bucket", identityName: "", lastError: null };
        await session.saveOperation(operation);
      }
      try {
        if (operation.stage === "deleting_bucket") {
          if (await this.engine.exists(operation)) {
            if (!await this.engine.owns(operation)) throw this.uncertainOwnership(operation);
            await session.assertLock();
            await this.engine.removeBucket(operation, () => session.assertLock());
          }
          if (await this.engine.exists(operation)) throw new Error("Bucket removal has not been confirmed");
          operation = await this.advance(session, operation, "bucket_removed");
        }
        if (operation.stage !== "bucket_removed") throw new Error("Invalid storage deletion checkpoint");
        // A bucket recreated outside this operation must never be deleted on a later retry.
        if (await this.engine.exists(operation)) throw this.uncertainOwnership(operation);
        await session.assertLock();
        await this.engine.revoke(operation, () => session.assertLock());
        await session.assertLock();
        await session.completeDelete(operation);
        return true;
      } catch (error) {
        return this.failed(session, operation, error);
      }
    });
  }

  list(projectId: string): Promise<ObjectStorage[]> {
    return this.repository.list(projectId);
  }

  async usable(idOrBucket: string): Promise<StorageCredentials | null> {
    // Reads use the same lock as transitions: no credentials are returned from an incomplete operation.
    return this.repository.exclusive(async (session) => {
      const record = await session.getRecord(idOrBucket);
      if (!record) return null;
      if (await session.getOperation(record.id)) throw new Error("Storage deletion is incomplete; retry deletion before using this storage");
      const { createdAt: _created, ...credentials } = publicStorage(record);
      return credentials;
    });
  }

  private async advance(session: StorageSession, operation: StorageOperation, stage: StorageOperation["stage"]) {
    await session.assertLock();
    const updated = { ...operation, stage, lastError: null };
    await session.saveOperation(updated);
    return updated;
  }

  private uncertainOwnership(operation: StorageOperation) {
    return new Error(`Bucket ownership cannot be confirmed. Operator repair required for storage operation ${operation.id}; inspect its journal record and bucket ownership tag before retrying`);
  }

  private async failed(session: StorageSession, operation: StorageOperation, error: unknown): Promise<never> {
    const message = error instanceof Error ? error.message : "Storage operation failed";
    // If the lock/connection is gone, leave the last durable checkpoint untouched.
    try {
      await session.assertLock();
      await session.recordError(operation.id, message.slice(0, 1000));
    } catch { /* The original error remains actionable; the operation is already durable. */ }
    // Python create-s3 and existing callers use the original collision error contract.
    if (message === `Bucket "${operation.bucketName}" already exists`) throw error;
    throw new Error(`${message} (storage operation ${operation.id}; retry the same ${operation.kind} request)`);
  }
}
