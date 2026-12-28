// Runs the Resource Plane test suite with containers, data and host ports that belong to this run only.
// The Docker-backed tests start, migrate and remove containers by name, so running them unisolated on a machine that has
// a Resource Plane of its own would disturb that Resource Plane. This wrapper gives the run a unique container prefix,
// its own data directory and its own free loopback host ports, and removes the containers it created when the run ends.
import {spawn, spawnSync} from "node:child_process";
import {randomBytes} from "node:crypto";
import fs from "node:fs";
import net from "node:net";
import path from "node:path";
import {fileURLToPath} from "node:url";

const appDir = path.resolve(path.dirname(fileURLToPath(import.meta.url)), "..");
const testFiles = fs
  .readdirSync(path.join(appDir, "tests"))
  .filter((name) => name.endsWith(".test.ts"))
  .sort()
  .map((name) => path.join("tests", name));
// Operator settings that could point tests at another Resource Plane instead of this run's containers.
const clearedEnvKeys = [
  "AWS_ENDPOINT_URL_S3",
  "AWS_REGION",
  "DATABASE_URL",
  "HOST_BIND_IP",
  "POSTGRES_HOST",
  "PUBLIC_HOST",
  "PUBLIC_POSTGRES_HOST",
  "PUBLIC_POSTGRES_PORT",
  "SEAWEEDFS_HOST",
];
const portConflict = /port is already allocated|address already in use|failed to bind host port/i;
const maxAttempts = 3;

function listenOnLoopback() {
  return new Promise((resolve, reject) => {
    const server = net.createServer();
    server.once("error", reject);
    server.listen(0, "127.0.0.1", () => {
      const address = server.address();
      if (!address || typeof address === "string") {
        server.close();
        reject(new Error("Could not allocate a loopback port"));
        return;
      }
      resolve({server, port: address.port});
    });
  });
}

async function allocateLoopbackPorts() {
  const listeners = [];
  try {
    const postgres = await listenOnLoopback();
    listeners.push(postgres);
    const seaweedfs = await listenOnLoopback();
    listeners.push(seaweedfs);
    return {postgresPort: postgres.port, seaweedfsPort: seaweedfs.port};
  } finally {
    for (const {server} of listeners) {
      await new Promise((resolve) => server.close(() => resolve()));
    }
  }
}

function runTests(env) {
  return new Promise((resolve) => {
    const child = spawn(
      path.join(appDir, "node_modules", ".bin", "tsx"),
      ["--test", "--test-force-exit", "--test-concurrency=1", ...testFiles],
      {cwd: appDir, stdio: ["inherit", "pipe", "pipe"], env},
    );
    let sawPortConflict = false;
    let recentOutput = "";
    const forward = (target, chunk) => {
      target.write(chunk);
      const text = recentOutput + chunk.toString("utf8");
      if (portConflict.test(text)) sawPortConflict = true;
      recentOutput = text.slice(-128);
    };
    child.stdout.on("data", (chunk) => forward(process.stdout, chunk));
    child.stderr.on("data", (chunk) => forward(process.stderr, chunk));
    child.on("error", (error) => {
      process.stderr.write(`${error.message}\n`);
      resolve({status: 1, sawPortConflict});
    });
    child.on("close", (code, signal) => {
      resolve({status: code ?? (signal ? 1 : 0), sawPortConflict});
    });
  });
}

let status = 1;
for (let attempt = 1; attempt <= maxAttempts; attempt += 1) {
  const prefix = `rp-test-${randomBytes(4).toString("hex")}`;
  // Inside .data (the Resource Plane's ignored data directory) so that Docker bind mounts resolve on every host.
  const dataDir = path.join(appDir, ".data", "test-runs", prefix);
  const containers = [`${prefix}-postgres`, `${prefix}-seaweedfs`];
  let retry = false;
  try {
    const {postgresPort, seaweedfsPort} = await allocateLoopbackPorts();
    fs.mkdirSync(dataDir, {recursive: true});
    const testEnv = {
      ...process.env,
      RESOURCE_PLANE_CONTAINER_PREFIX: prefix,
      DATA_DIR: dataDir,
      POSTGRES_PORT: String(postgresPort),
      SEAWEEDFS_S3_PORT: String(seaweedfsPort),
    };
    for (const key of clearedEnvKeys) delete testEnv[key];
    const result = await runTests(testEnv);
    status = result.status;
    if (status !== 0 && result.sawPortConflict && attempt < maxAttempts) {
      retry = true;
      process.stderr.write(
        `Resource Plane test run hit a host port conflict; retrying with new loopback ports (attempt ${attempt + 1} of ${maxAttempts}).\n`,
      );
    }
  } finally {
    // Only the containers this run named; the rest of the machine's Docker state is left alone.
    for (const name of containers) spawnSync("docker", ["rm", "-f", name], {stdio: "ignore"});
    fs.rmSync(dataDir, {recursive: true, force: true});
    // Removes the run's parent directories only when they are empty, so .data keeps anything else in it.
    for (const dir of [path.dirname(dataDir), path.dirname(path.dirname(dataDir))]) {
      try {
        fs.rmdirSync(dir);
      } catch {
        // Not empty, or already gone.
      }
    }
  }
  if (!retry) break;
}
process.exit(status);
