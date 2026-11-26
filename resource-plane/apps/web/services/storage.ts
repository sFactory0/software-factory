/** Object Storage lifecycle: callers share one durable, serialized provisioning seam. */
export * from "../lib/storage-helpers";
export { ensureAdminIdentity, type S3Config, type S3Identity } from "./storage/_iam";
import type { ObjectStorage, StorageCredentials } from "../lib/storage-helpers";
import { ensureSystemReady } from "./bootstrap";
import { getStorageAdminCredentials } from "./master-credentials";
import { storageS3Client, SeaweedStorageEngine } from "./storage/_engine";
import { StorageLifecycle } from "./storage/_lifecycle";
import { PostgresStorageRepository } from "./storage/_repository";

export const DEFAULT_S3_ENDPOINT = process.env.AWS_ENDPOINT_URL_S3 ||
  (process.env.PUBLIC_POSTGRES_HOST ? `http://${process.env.PUBLIC_POSTGRES_HOST}:8333` : "http://localhost:8333");
export const DEFAULT_S3_REGION = process.env.AWS_REGION || "us-east-1";
export const getAdminAccessKey = () => getStorageAdminCredentials().accessKeyId;
export const getAdminSecretKey = () => getStorageAdminCredentials().secretAccessKey;

export interface CreateObjectStorageInput {
  projectId: string;
  bucketName: string;
  endpoint?: string;
  region?: string;
}

const lifecycle = new StorageLifecycle(new PostgresStorageRepository(), new SeaweedStorageEngine());

export function getAdminS3Client(endpoint = DEFAULT_S3_ENDPOINT) {
  return storageS3Client({ endpoint, region: DEFAULT_S3_REGION });
}

export async function createObjectStorage(input: CreateObjectStorageInput): Promise<ObjectStorage> {
  await ensureSystemReady();
  return lifecycle.create({ ...input, endpoint: input.endpoint?.trim() || DEFAULT_S3_ENDPOINT,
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

export async function createObjectStorageFn(opts: { data: CreateObjectStorageInput }) {
  return createObjectStorage(opts.data);
}
export async function listObjectStoragesFn(opts: { data: string } | string) {
  return listObjectStorages(typeof opts === "string" ? opts : opts.data);
}
export async function getStorageCredentialsFn(opts: { data: string } | string) {
  return getStorageCredentials(typeof opts === "string" ? opts : opts.data);
}
export async function deleteObjectStorageFn(opts: { data: { id: string } } | string) {
  return deleteObjectStorage(typeof opts === "string" ? opts : opts.data.id);
}
