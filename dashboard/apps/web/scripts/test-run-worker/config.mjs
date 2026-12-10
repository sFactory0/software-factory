// Testing Worker settings. Credentials are read here and passed only to the suite environment built below.
import os from "node:os";
import path from "node:path";

export class WorkerConfigError extends Error {}

// The backend renews a lease to 60 seconds on every heartbeat, so heartbeats must come well inside that window.
export const LEASE_SECONDS = 60;
export const HEARTBEAT_SECONDS = 15;

const SUITE_ENVIRONMENT_NAMES = [
  "PATH",
  "HOME",
  "LANG",
  "TMPDIR",
  "DOCKER_HOST",
  "GH_TOKEN",
  "GITHUB_TOKEN",
  "GH_ORG_NAME",
  "GH_ORG",
  "FACTORY_AUTOMATION_BASE_IMAGE",
  "FACTORY_INSTANCE_ROLE",
  "CHROME_PATH",
  "FFMPEG_PATH",
  "FACTORY_REVISION",
];

function required(env, name) {
  const value = env[name];
  if (!value || !value.trim()) throw new WorkerConfigError(`${name} is required for the Testing Worker`);
  return value.trim();
}

function integer(env, name, fallback, {min, max}) {
  const raw = env[name];
  if (raw === undefined || raw === "") return fallback;
  if (!/^\d+$/.test(raw)) throw new WorkerConfigError(`${name} must be a whole number`);
  const value = Number(raw);
  if (value < min || value > max) throw new WorkerConfigError(`${name} must be between ${min} and ${max}`);
  return value;
}

/**
 * @param {Record<string, string | undefined>} env
 * @param {{repoRoot: string}} defaults
 */
export function workerConfig(env, {repoRoot}) {
  const stateRoot = path.resolve(required(env, "FACTORY_TESTING_STATE_DIR"));
  const reportsRoot = path.resolve(required(env, "FACTORY_TESTING_REPORTS_DIR"));
  if (stateRoot === reportsRoot || reportsRoot.startsWith(`${stateRoot}${path.sep}`) || stateRoot.startsWith(`${reportsRoot}${path.sep}`)) {
    throw new WorkerConfigError("FACTORY_TESTING_STATE_DIR and FACTORY_TESTING_REPORTS_DIR must not overlap");
  }
  return {
    backendUrl: required(env, "FACTORY_TESTING_BACKEND_URL"),
    username: required(env, "WEB_UI_USERNAME"),
    password: required(env, "WEB_UI_PASSWORD"),
    runnerImage: required(env, "FACTORY_TESTING_RUNNER_IMAGE"),
    workerId: env.FACTORY_TESTING_WORKER_ID?.trim() || `testing-worker-${os.hostname()}-${process.pid}`,
    repoRoot: path.resolve(env.FACTORY_TESTING_REPO_ROOT || repoRoot),
    stateRoot,
    reportsRoot,
    pollSeconds: integer(env, "FACTORY_TESTING_POLL_SECONDS", 5, {min: 1, max: 300}),
    timeoutMinutes: integer(env, "FACTORY_TESTING_TIMEOUT_MINUTES", 45, {min: 1, max: 180}),
  };
}

/**
 * Builds the environment the live suite and its services inherit. The OpenCode key is never read from here: the
 * Factory Backend supplies it per claim (runtime_secrets), so it cannot be inherited from the host.
 */
export function suiteEnvironment(env) {
  const result = {};
  for (const name of SUITE_ENVIRONMENT_NAMES) {
    if (env[name] !== undefined && env[name] !== "") result[name] = env[name];
  }
  return result;
}
