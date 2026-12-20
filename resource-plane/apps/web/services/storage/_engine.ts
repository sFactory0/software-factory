import {
  S3Client, CreateBucketCommand, DeleteBucketCommand, HeadBucketCommand,
  GetBucketTaggingCommand, PutBucketTaggingCommand, ListObjectsV2Command, DeleteObjectsCommand,
} from "@aws-sdk/client-s3";
import { getStorageAdminCredentials } from "../master-credentials";
import { isLocalOrPublicPostgresHost } from "../../lib/runtime-constants";
import { FileStorageIam } from "./_iam";
import type { StorageEngine, StorageOperation, StorageRecord } from "./_types";

export const OWNERSHIP_TAG = "software-factory-storage";
const isMissing = (error: unknown) => {
  const e = error as { name?: string; $metadata?: { httpStatusCode?: number } };
  return e?.name === "NoSuchBucket" || e?.name === "NotFound" || e?.$metadata?.httpStatusCode === 404;
};

function internalEndpoint(endpoint: string): string {
  const url = new URL(endpoint);
  if (process.env.SEAWEEDFS_HOST && isLocalOrPublicPostgresHost(url.hostname, process.env)) {
    url.hostname = process.env.SEAWEEDFS_HOST;
  }
  return url.toString();
}

export function storageS3Client(storage: Pick<StorageRecord, "endpoint" | "region">, credentials = getStorageAdminCredentials()) {
  return new S3Client({ endpoint: internalEndpoint(storage.endpoint), region: storage.region,
    credentials, forcePathStyle: true, maxAttempts: 1,
    requestHandler: { connectionTimeout: 5000, requestTimeout: 15000 } });
}

export class SeaweedStorageEngine implements StorageEngine {
  constructor(
    private readonly iam: Pick<FileStorageIam, "grant" | "revoke"> = new FileStorageIam(),
    private readonly clientFor = storageS3Client,
    private readonly pause = (ms: number) => new Promise<void>((resolve) => setTimeout(resolve, ms)),
  ) {}

  private async use<T>(storage: StorageRecord, run: (client: S3Client) => Promise<T>, ownCredentials = false) {
    const client = this.clientFor(storage, ownCredentials ? storage : undefined);
    try { return await run(client); } finally { client.destroy(); }
  }

  exists(storage: StorageRecord): Promise<boolean> {
    return this.use(storage, async (client) => {
      try { await client.send(new HeadBucketCommand({ Bucket: storage.bucketName })); return true; }
      catch (error) { if (isMissing(error)) return false; throw error; }
    });
  }

  owns(storage: StorageRecord): Promise<boolean> {
    // Legacy rows are existing ownership records; new storage requires its durable marker.
    if (!storage.ownershipToken) return Promise.resolve(true);
    return this.use(storage, async (client) => {
      try {
        const result = await client.send(new GetBucketTaggingCommand({ Bucket: storage.bucketName }));
        return result.TagSet?.some((tag) => tag.Key === OWNERSHIP_TAG && tag.Value === storage.ownershipToken) ?? false;
      } catch (error) {
        if (isMissing(error) || (error as Error).name === "NoSuchTagSet") return false;
        throw error;
      }
    });
  }

  async create(storage: StorageOperation, check: () => Promise<void> = async () => {}) {
    await this.use(storage, async (client) => {
      await check();
      try { await client.send(new CreateBucketCommand({ Bucket: storage.bucketName })); }
      catch (error) {
        if (["BucketAlreadyExists", "BucketAlreadyOwnedByYou"].includes((error as Error).name)) {
          throw new Error(`Bucket "${storage.bucketName}" already exists`);
        }
        throw error;
      }
      // Only the successful creator tags the bucket. A lost create response is deliberately ambiguous.
      await check();
      await client.send(new PutBucketTaggingCommand({ Bucket: storage.bucketName,
        Tagging: { TagSet: [{ Key: OWNERSHIP_TAG, Value: storage.ownershipToken! }] } }));
    });
  }

  async grant(storage: StorageOperation, check: () => Promise<void> = async () => {}) {
    await this.iam.grant(storage, check);
    await this.verifyCredentials(storage, true);
  }

  async revoke(storage: StorageOperation, check: () => Promise<void> = async () => {}) {
    await this.iam.revoke(storage, check);
    await this.verifyCredentials(storage, false);
  }

  private async verifyCredentials(storage: StorageOperation, active: boolean) {
    await this.use(storage, async (client) => {
      for (let attempt = 0; attempt < 20; attempt++) {
        try {
          await client.send(new ListObjectsV2Command({ Bucket: storage.bucketName, MaxKeys: 1 }));
          if (active) return;
        } catch (error) {
          const name = (error as Error).name;
          // Only an explicit unknown-key response proves removal. 404, network errors and
          // permission denials can occur with a still-active key and are not proof.
          if (!active && ["InvalidAccessKeyId", "InvalidAccessKeyID"].includes(name)) return;
          if (active && !["InvalidAccessKeyId", "InvalidAccessKeyID", "SignatureDoesNotMatch", "AccessDenied"].includes(name)) throw error;
        }
        await this.pause(100);
      }
      throw new Error(`S3 credential ${active ? "activation" : "revocation"} could not be confirmed; retry the operation`);
    }, true);
  }

  async removeBucket(storage: StorageOperation, check: () => Promise<void> = async () => {}) {
    await this.use(storage, async (client) => {
      let continuation: string | undefined;
      const visited = new Set<string>();
      try {
        do {
          const page = await client.send(new ListObjectsV2Command({ Bucket: storage.bucketName, ContinuationToken: continuation }));
          const objects = (page.Contents ?? []).filter((object) => object.Key !== undefined).map((object) => ({ Key: object.Key! }));
          for (let start = 0; start < objects.length; start += 1000) {
            await check();
            const deleted = await client.send(new DeleteObjectsCommand({ Bucket: storage.bucketName,
              Delete: { Objects: objects.slice(start, start + 1000), Quiet: true } }));
            if (deleted.Errors?.length) throw new Error("Some bucket objects could not be deleted; retry deletion");
          }
          continuation = page.IsTruncated ? page.NextContinuationToken : undefined;
          if (page.IsTruncated && (!continuation || visited.has(continuation))) throw new Error("Invalid bucket pagination; retry deletion");
          if (continuation) visited.add(continuation);
        } while (continuation);
        await check();
        await client.send(new DeleteBucketCommand({ Bucket: storage.bucketName }));
      } catch (error) { if (!isMissing(error)) throw error; }
    });
  }
}
