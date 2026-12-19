// Optional Testing Worker for a Local Factory (ADR 0183). Missing tools disable Testing only; the factory still starts.
import {spawnSync} from "node:child_process";
import fs from "node:fs";
import path from "node:path";

const onPath = (command, env) => (env.PATH || "").split(path.delimiter).some((dir) => dir && fs.existsSync(path.join(dir, command)));

export const defaultProbe = {
  commandOnPath: onPath,
  fileExists: (file) => fs.existsSync(file),
  dockerReachable(env) {
    const result = spawnSync("docker", ["info", "--format", "{{.ServerVersion}}"], {env, encoding: "utf8", timeout: 10_000});
    return result.status === 0;
  },
};

/**
 * Decides whether a Testing Worker can run beside this Local Factory, and with which environment.
 * The worker receives only what the live suite and its local backend need, never the whole shell environment.
 */
export function testingWorkerPlan({env, dataDir, backendUrl, login, probe = defaultProbe, workerId = `local-factory-${process.pid}`}) {
  const missing = [];
  if (!probe.commandOnPath("ffmpeg", env)) missing.push("ffmpeg");
  const chrome = env.CHROME_PATH || "chromium";
  const chromeFound = chrome.includes(path.sep) ? probe.fileExists(chrome) : probe.commandOnPath(chrome, env);
  if (!chromeFound) missing.push("Chromium (set CHROME_PATH)");
  if (!probe.dockerReachable(env)) missing.push("a reachable Docker daemon");
  if (missing.length) return {ok: false, reason: `missing ${missing.join(", ")}`};
  const pick = (...names) => Object.fromEntries(names.filter((name) => env[name]).map((name) => [name, env[name]]));
  return {
    ok: true,
    env: {
      PATH: env.PATH ?? "",
      HOME: env.HOME ?? "",
      FACTORY_TESTING_BACKEND_URL: backendUrl,
      WEB_UI_USERNAME: login.username,
      WEB_UI_PASSWORD: login.password,
      FACTORY_TESTING_RUNNER_IMAGE: "local-factory",
      FACTORY_TESTING_WORKER_ID: workerId,
      FACTORY_TESTING_STATE_DIR: path.join(dataDir, "testing-state"),
      FACTORY_TESTING_REPORTS_DIR: path.join(dataDir, "testing-reports"),
      FFMPEG_PATH: env.FFMPEG_PATH || "ffmpeg",
      CHROME_PATH: chrome,
      FACTORY_AUTOMATION_BASE_IMAGE: env.FACTORY_AUTOMATION_BASE_IMAGE || "factory-automation-runtime:local",
      ...pick("DOCKER_HOST", "GH_TOKEN", "GITHUB_TOKEN", "GH_ORG_NAME", "OPENCODE_GO_API_KEY"),
    },
  };
}
