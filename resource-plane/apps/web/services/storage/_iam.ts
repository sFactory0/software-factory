import crypto from "node:crypto";
import fs from "node:fs/promises";
import path from "node:path";
import { z } from "zod";
import { inspectContainer, killContainer } from "../docker";
import { SEAWEEDFS_CONTAINER_NAME } from "../bootstrap";
import { getStorageAdminCredentials } from "../master-credentials";
import type { StorageOperation } from "./_types";

const identitySchema = z.object({
  name: z.string(),
  credentials: z.array(z.object({ accessKey: z.string(), secretKey: z.string() }).passthrough()),
  actions: z.array(z.string()),
}).passthrough();
const configSchema = z.object({ identities: z.array(identitySchema) }).passthrough();
export type S3Config = z.infer<typeof configSchema>;
export type S3Identity = z.infer<typeof identitySchema>;

export async function resolveS3ConfigPath(): Promise<string> {
  // DATA_DIR is the web process's view of the directory bind, unlike HOST_DATA_DIR.
  if (process.env.DATA_DIR) return path.resolve(process.env.DATA_DIR, "seaweedfs/s3.json");
  const container = await inspectContainer(SEAWEEDFS_CONTAINER_NAME);
  const bind = container?.HostConfig.Binds?.find((entry) => /^.*:\/data(?::[^:]*)?$/.test(entry));
  if (bind) return path.join(bind.slice(0, bind.indexOf(":/data")), "s3.json");
  return path.resolve(process.cwd(), ".data/seaweedfs/s3.json");
}

export class FileStorageIam {
  constructor(
    private readonly configPath = resolveS3ConfigPath,
    private readonly reload = () => killContainer(SEAWEEDFS_CONTAINER_NAME, "SIGHUP"),
    private readonly adminCredentials = getStorageAdminCredentials,
  ) {}

  async grant(operation: StorageOperation, check: () => Promise<void> = async () => {}) {
    await this.mutate((config) => {
      const matchingName = config.identities.find((id) => id.name === operation.identityName);
      const matchingKey = config.identities.filter((id) => id.credentials.some((credential) => credential.accessKey === operation.accessKeyId));
      if ((matchingName && matchingName.credentials.some((key) => key.accessKey !== operation.accessKeyId || key.secretKey !== operation.secretAccessKey)) ||
          matchingKey.some((id) => id.name !== operation.identityName)) {
        throw new Error("Storage IAM identity conflicts with an existing identity; operator repair required");
      }
      const identity: S3Identity = {
        name: operation.identityName,
        credentials: [{ accessKey: operation.accessKeyId, secretKey: operation.secretAccessKey }],
        actions: ["Read", "List", "Tagging", "Write"].map((action) => `${action}:${operation.bucketName}`),
      };
      if (matchingName) Object.assign(matchingName, identity);
      else config.identities.push(identity);
    }, check);
  }

  async revoke(operation: StorageOperation, check: () => Promise<void> = async () => {}) {
    await this.mutate((config) => {
      // Remove only our exact credential, never another identity sharing bucket permissions.
      config.identities = config.identities.flatMap((identity) => {
        if (!identity.credentials.some((key) => key.accessKey === operation.accessKeyId)) return [identity];
        if (identity.name === "admin" || identity.actions.includes("Admin")) {
          throw new Error("Refusing to revoke an administrative storage identity");
        }
        const credentials = identity.credentials.filter((key) => key.accessKey !== operation.accessKeyId);
        return credentials.length ? [{ ...identity, credentials }] : [];
      });
    }, check);
  }

  private async mutate(update: (config: S3Config) => void, check: () => Promise<void>) {
    await check();
    const target = await this.configPath();
    // A malformed or missing authoritative config is an error, never an empty identity list.
    const source = await fs.open(target, "r");
    let config: S3Config;
    let owner: { uid: number; gid: number };
    try {
      owner = await source.stat();
      config = configSchema.parse(JSON.parse(await source.readFile("utf8")));
    } finally { await source.close(); }
    const admin = this.adminCredentials();
    const validAdmin = config.identities.some((identity) => identity.actions.includes("Admin") &&
      identity.credentials.some((key) => key.accessKey === admin.accessKeyId && key.secretKey === admin.secretAccessKey));
    if (!validAdmin) throw new Error("Authoritative S3 config does not contain the configured admin credentials; repair it before retrying");
    update(config);
    const temporary = `${target}.tmp.${crypto.randomUUID()}`;
    try {
      const handle = await fs.open(temporary, "wx", 0o600);
      try {
        await handle.chown(owner.uid, owner.gid);
        await handle.writeFile(JSON.stringify(config, null, 2) + "\n");
        await handle.sync();
      } finally { await handle.close(); }
      await check();
      await fs.rename(temporary, target);
      const directory = await fs.open(path.dirname(target), "r");
      try { await directory.sync(); } finally { await directory.close(); }
    } finally { await fs.rm(temporary, { force: true }); }
    await check();
    await this.reload();
  }
}

/** Legacy administrative helper retained for existing callers; lifecycle operations preserve admin identities. */
export function ensureAdminIdentity(config: S3Config) {
  const credentials = getStorageAdminCredentials();
  const entry = {
    name: "admin", credentials: [{ accessKey: credentials.accessKeyId, secretKey: credentials.secretAccessKey }],
    actions: ["Admin", "Read", "List", "Tagging", "Write"],
  };
  const admin = config.identities.find((identity) => identity.name === "admin");
  if (admin) Object.assign(admin, entry);
  else config.identities.unshift(entry);
}
