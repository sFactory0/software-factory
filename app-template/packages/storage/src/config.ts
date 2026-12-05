/** Connection settings for one S3 bucket, read from the AWS SDK variables `modal-sandbox projects provision <repo> object-storage` records in `staging.env`. */
export interface StorageConfig {
  accessKeyId: string;
  secretAccessKey: string;
  /** The S3 endpoint URL, for example `https://s3.example.com`. */
  endpoint: string;
  region: string;
  bucket: string;
}

/**
 * The Local Environment object storage, matching the local definition in
 * `payload/docker-compose.storage.yml`.
 */
export const DEFAULT_LOCAL_STORAGE: Readonly<StorageConfig> = {
  accessKeyId: "local-access-key",
  secretAccessKey: "local-secret-key",
  endpoint: "http://localhost:8333",
  region: "us-east-1",
  bucket: "app",
};

/** What `create-s3` writes when the Resource Plane names no region. */
const DEFAULT_REGION = "us-east-1";

export interface ResolveStorageConfigOptions {
  /**
   * The prefix `create-s3 --prefix` put in front of the variable names, for
   * example `ASSETS_` for `ASSETS_S3_BUCKET_NAME`. Default: none.
   */
  prefix?: string;
}

/**
 * Resolves the object-storage settings from the environment.
 *
 * - `AWS_ENDPOINT_URL_S3`, `AWS_ACCESS_KEY_ID`, `AWS_SECRET_ACCESS_KEY` and
 *   `S3_BUCKET_NAME` are required once an endpoint is set, and `AWS_REGION`
 *   defaults to `us-east-1`. A variable that is missing is an error naming it,
 *   so a half-configured Staging Environment never falls back to local values.
 * - When `AWS_ENDPOINT_URL_S3` is unset, the Local Environment object storage
 *   is used.
 */
export function resolveStorageConfig(
  env: NodeJS.ProcessEnv = process.env,
  options: ResolveStorageConfigOptions = {},
): StorageConfig {
  const prefix = options.prefix ?? "";
  const read = (name: string) => env[`${prefix}${name}`]?.trim() || undefined;

  const endpoint = read("AWS_ENDPOINT_URL_S3");
  if (!endpoint) return { ...DEFAULT_LOCAL_STORAGE };

  const accessKeyId = read("AWS_ACCESS_KEY_ID");
  const secretAccessKey = read("AWS_SECRET_ACCESS_KEY");
  const bucket = read("S3_BUCKET_NAME");
  const missing = [
    ["AWS_ACCESS_KEY_ID", accessKeyId],
    ["AWS_SECRET_ACCESS_KEY", secretAccessKey],
    ["S3_BUCKET_NAME", bucket],
  ]
    .filter(([, value]) => !value)
    .map(([name]) => `${prefix}${name}`);
  if (missing.length > 0) {
    throw new Error(
      `${prefix}AWS_ENDPOINT_URL_S3 is set but ${missing.join(", ")} ${
        missing.length === 1 ? "is" : "are"
      } not`,
    );
  }

  return {
    accessKeyId: accessKeyId!,
    secretAccessKey: secretAccessKey!,
    endpoint,
    region: read("AWS_REGION") ?? DEFAULT_REGION,
    bucket: bucket!,
  };
}
