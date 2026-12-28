/** Object Storage lifecycle: callers share one durable, serialized provisioning seam. */
export * from "../lib/storage-helpers";
export { type S3Config, type S3Identity } from "./storage/_iam";
import type { ObjectStorage, StorageCredentials } from "../lib/storage-helpers";
import {
  resolveDefaultS3Endpoint,
  resolveDefaultS3Region,
} from "../lib/runtime-constants";
import { ensureSystemReady } from "./bootstrap";
import { storageS3Client, SeaweedStorageEngine } from "./storage/_engine";
import { StorageLifecycle } from "./storage/_lifecycle";
import { PostgresStorageRepository } from "./storage/_repository";

export const DEFAULT_S3_ENDPOINT = resolveDefaultS3Endpoint(process.env);
export const DEFAULT_S3_REGION = resolveDefaultS3Region(process.env);

function currentDefaultS3Endpoint(): string {
  return resolveDefaultS3Endpoint(process.env);
}

export interface CreateObjectStorageInput {
  projectId: string;
  bucketName: string;
  endpoint?: string;
  region?: string;
}

const lifecycle = new StorageLifecycle(new PostgresStorageRepository(), new SeaweedStorageEngine());

export function getAdminS3Client(endpoint = currentDefaultS3Endpoint()) {
  return storageS3Client({ endpoint, region: DEFAULT_S3_REGION });
}

export async function createObjectStorage(input: CreateObjectStorageInput): Promise<ObjectStorage> {
  await ensureSystemReady();
  return lifecycle.create({ ...input, endpoint: input.endpoint?.trim() || currentDefaultS3Endpoint(),
    region: input.region?.trim() || DEFAULT_S3_REGION });
}

export async function listObjectStorages(projectId: string): Promise<ObjectStorage[]> {
  await ensureSystemReady();
  return lifecycle.list(projectId);
}

export async function getStorageCredentials(idOrBucket: string): Promise<StorageCredentials | null> {
  await ensureSystemReady();
  return lifecycle.usable(idOrBucket);
}

export async function deleteObjectStorage(id: string): Promise<boolean> {
  await ensureSystemReady();
  return lifecycle.delete(id);
}
