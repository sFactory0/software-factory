/**
 * Shared Resource Plane runtime facts (ADR 0148).
 *
 * A leaf module: it imports nothing from db/, services/ or app/, so both db/index.ts
 * and services/bootstrap.ts can use it without an import cycle.
 */
export type RuntimeEnvironment = Record<string, string | undefined>;

/** PostgreSQL's listening port inside its container and on the default host binding. */
export const DEFAULT_POSTGRES_PORT = 5432;
export const FALLBACK_POSTGRES_PORT = 54320;
export const POSTGRES_INTERNAL_PORT = DEFAULT_POSTGRES_PORT;
export const POSTGRES_CONTAINER_PORT_KEY = `${POSTGRES_INTERNAL_PORT}/tcp`;
export const SEAWEEDFS_S3_PORT = 8333;
export const SEAWEEDFS_S3_PORT_ENV = "SEAWEEDFS_S3_PORT";
export const SEAWEEDFS_CONTAINER_PORT_KEY = `${SEAWEEDFS_S3_PORT}/tcp`;
export const SYSTEM_DATABASE_NAME = "neon_control_plane";
export const DEFAULT_REGION = "us-east-1";
export const DEFAULT_CADDY_DIR = "/opt/caddy";
export const CLOUDFLARE_DNS_API_TOKEN_ENV = "CLOUDFLARE_DNS_API_TOKEN";
export const LOCAL_S3_ENDPOINT = `http://localhost:${SEAWEEDFS_S3_PORT}`;

export const STORAGE_OPERATION_KINDS = ["create", "delete"] as const;
export type StorageOperationKind = (typeof STORAGE_OPERATION_KINDS)[number];
export const STORAGE_OPERATION_STAGES = [
  "reserved",
  "creating_bucket",
  "bucket_created",
  "deleting_bucket",
  "bucket_removed",
] as const;
export type StorageOperationStage = (typeof STORAGE_OPERATION_STAGES)[number];

/** Resolves the host clients use for Postgres: PUBLIC_POSTGRES_HOST, then PUBLIC_HOST, then fallback. */
export function resolvePublicPostgresHost(
  env: RuntimeEnvironment,
  fallback = "localhost",
): string {
  return env.PUBLIC_POSTGRES_HOST || env.PUBLIC_HOST || fallback;
}

/** True when the hostname is loopback or one of the configured public Postgres hosts. */
export function isLocalOrPublicPostgresHost(
  hostname: string,
  env: RuntimeEnvironment,
): boolean {
  return ["localhost", "127.0.0.1", env.PUBLIC_POSTGRES_HOST, env.PUBLIC_HOST].includes(hostname);
}

/** Parses a configured host-port override, returning null when unset or invalid. */
export function parsePortOverride(value: string | undefined): number | null {
  if (!value?.trim()) return null;
  const port = Number(value.trim());
  return Number.isInteger(port) && port > 0 && port <= 65535 ? port : null;
}

/** Resolves the SeaweedFS S3 host port: SEAWEEDFS_S3_PORT override, then the default 8333. */
export function resolveSeaweedFSPort(env: RuntimeEnvironment): number {
  return parsePortOverride(env[SEAWEEDFS_S3_PORT_ENV]) ?? SEAWEEDFS_S3_PORT;
}

/** Resolves the S3 endpoint with the same public-host precedence as Postgres credentials. */
export function resolveDefaultS3Endpoint(
  env: RuntimeEnvironment,
): string {
  return (
    env.AWS_ENDPOINT_URL_S3 ||
    `http://${resolvePublicPostgresHost(env)}:${resolveSeaweedFSPort(env)}`
  );
}

export function resolveDefaultS3Region(
  env: RuntimeEnvironment,
): string {
  return env.AWS_REGION || DEFAULT_REGION;
}
