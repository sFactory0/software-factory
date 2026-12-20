import type { ObjectStorage } from "../../lib/storage-helpers";
import type { StorageOperationKind, StorageOperationStage } from "../../lib/runtime-constants";

export interface CreateStorageInput {
  projectId: string;
  bucketName: string;
  endpoint: string;
  region: string;
}

export interface StorageRecord extends ObjectStorage {
  ownershipToken: string | null;
}

export interface StorageOperation extends StorageRecord {
  kind: StorageOperationKind;
  stage: StorageOperationStage;
  identityName: string;
  lastError: string | null;
}

export interface StorageSession {
  assertLock(): Promise<void>;
  projectExists(id: string): Promise<boolean>;
  getRecord(id: string): Promise<StorageRecord | null>;
  findBucket(name: string): Promise<StorageRecord | null>;
  getOperation(idOrBucket: string): Promise<StorageOperation | null>;
  saveOperation(operation: StorageOperation): Promise<void>;
  recordError(id: string, message: string): Promise<void>;
  completeCreate(operation: StorageOperation): Promise<StorageRecord>;
  completeDelete(operation: StorageOperation): Promise<void>;
}

export interface StorageRepository {
  exclusive<T>(run: (session: StorageSession) => Promise<T>): Promise<T>;
  getRecord(idOrBucket: string): Promise<StorageRecord | null>;
  getOperation(idOrBucket: string): Promise<StorageOperation | null>;
  list(projectId: string): Promise<ObjectStorage[]>;
}

export interface StorageEngine {
  exists(storage: StorageRecord): Promise<boolean>;
  owns(storage: StorageRecord): Promise<boolean>;
  create(storage: StorageOperation, check?: () => Promise<void>): Promise<void>;
  grant(storage: StorageOperation, check?: () => Promise<void>): Promise<void>;
  removeBucket(storage: StorageOperation, check?: () => Promise<void>): Promise<void>;
  revoke(storage: StorageOperation, check?: () => Promise<void>): Promise<void>;
}

export function publicStorage(record: StorageRecord): ObjectStorage {
  const { ownershipToken: _ownership, ...storage } = record;
  return storage;
}
