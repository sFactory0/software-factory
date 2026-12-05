import path from "node:path";
import { PACKAGES, freePort, run, tryRun } from "./helpers.js";

// The factory's own local object-storage definition, as a project receives it.
const COMPOSE_FILE = path.join(PACKAGES, "storage/payload/docker-compose.storage.yml");
const NETWORK_OVERRIDE = path.join(import.meta.dirname, "storage-network.compose.yml");
/** The service name in the payload; other containers on the network reach it by this name. */
export const STORAGE_HOST = "object-storage";
export const S3_ACCESS_KEY = "local-access-key";
export const S3_SECRET_KEY = "local-secret-key";

/** SeaweedFS started from the storage package's payload with `docker compose`. */
export class SeaweedFsContainer {
  private constructor(
    readonly name: string,
    readonly port: number,
    private readonly env: NodeJS.ProcessEnv,
    private readonly overrideNetwork: boolean,
  ) {}

  /** With `network` (which must exist), the container joins it instead of the project network. */
  static async start(options: { name: string; network?: string }): Promise<SeaweedFsContainer> {
    const port = await freePort();
    const env: NodeJS.ProcessEnv = { S3_LOCAL_PORT: String(port), STORAGE_CONTAINER_NAME: options.name };
    if (options.network) env.STORAGE_TEST_NETWORK = options.network;
    const container = new SeaweedFsContainer(options.name, port, env, Boolean(options.network));
    container.up();
    return container;
  }

  /** The AWS SDK variables Provisioning records in `staging.env`, for a process on the host. */
  hostEnv(bucket: string): NodeJS.ProcessEnv {
    return this.envFor(`http://127.0.0.1:${this.port}`, bucket);
  }

  /** The same variables for a container on the shared network, by alias. */
  envFor(endpoint: string, bucket: string): NodeJS.ProcessEnv {
    return {
      AWS_ACCESS_KEY_ID: S3_ACCESS_KEY,
      AWS_SECRET_ACCESS_KEY: S3_SECRET_KEY,
      AWS_ENDPOINT_URL_S3: endpoint,
      AWS_REGION: "us-east-1",
      S3_BUCKET_NAME: bucket,
    };
  }

  stop(): void {
    this.compose(["stop"]);
  }

  restart(): void {
    this.up();
  }

  remove(): void {
    tryRun("docker", this.composeArgs(["down", "-v"]), { env: this.env });
  }

  private up(): void {
    this.compose(["up", "-d", "--wait", "--wait-timeout", "120"]);
  }

  private composeArgs(rest: string[]): string[] {
    const files = ["-f", COMPOSE_FILE, ...(this.overrideNetwork ? ["-f", NETWORK_OVERRIDE] : [])];
    return ["compose", "-p", this.name, ...files, ...rest];
  }

  private compose(rest: string[]): void {
    run("docker", this.composeArgs(rest), { env: this.env });
  }
}
