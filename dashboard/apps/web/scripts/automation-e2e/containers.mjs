// Removes automation runtime containers whose state lives under one isolated test data directory.
import {spawnSync} from "node:child_process";
import path from "node:path";

function automationContainerIds() {
  // Staging labels runtime containers with `software-factory.automation-run.staging` instead of the
  // canonical live key. List by the instance label too, then keep only containers whose /state
  // mount is inside this run's data directory.
  const ids = new Set();
  for (const filter of ["label=software-factory.automation-run", "label=software-factory.instance"]) {
    const listed = spawnSync("docker", ["ps", "-aq", "--filter", filter], {encoding: "utf8", timeout: 30_000});
    for (const id of String(listed.stdout || "").split("\n")) {
      if (id.trim()) ids.add(id.trim());
    }
  }
  return [...ids];
}

function stateSources(ids) {
  if (!ids.length) return [];
  const inspected = spawnSync("docker", ["inspect", "--format", "{{json .Mounts}}", ...ids], {encoding: "utf8", timeout: 30_000});
  return String(inspected.stdout || "").split("\n").map((line) => {
    try {
      return JSON.parse(line).find((mount) => mount.Destination === "/state")?.Source || "";
    } catch {
      return "";
    }
  });
}

/** Force-removes every automation container whose /state mount is inside dataDir. Never throws. */
export function removeAutomationContainersUnder(dataDir) {
  const ids = automationContainerIds();
  const sources = stateSources(ids);
  const prefix = `${path.resolve(dataDir)}${path.sep}`;
  const doomed = ids.filter((_, index) => String(sources[index] || "").startsWith(prefix));
  if (doomed.length) spawnSync("docker", ["rm", "-f", ...doomed], {encoding: "utf8", timeout: 60_000});
  return doomed.length;
}
