import { spawnSync } from "node:child_process";
import fs from "node:fs";
import path from "node:path";
import { describe, expect, it } from "vitest";

const COMPOSE_FILE = path.resolve(
  import.meta.dirname,
  "../payload/docker-compose.db.yml",
);
const compose = fs.readFileSync(COMPOSE_FILE, "utf8");

const hasCompose =
  spawnSync("docker", ["compose", "version"], { stdio: "ignore" }).status === 0;

function containerName(project: string, overrides: NodeJS.ProcessEnv = {}): string {
  const env = { ...process.env };
  // Do not let the caller's shell decide the default this test is checking.
  delete env.COMPOSE_PROJECT_NAME;
  delete env.DATABASE_CONTAINER_NAME;
  Object.assign(env, overrides);

  const result = spawnSync(
    "docker",
    ["compose", "-p", project, "-f", COMPOSE_FILE, "config"],
    { encoding: "utf8", env },
  );
  expect(result.status, result.stderr).toBe(0);
  return result.stdout.match(/^\s*container_name:\s*(\S+)/m)?.[1] ?? "";
}

describe("payload/docker-compose.db.yml", () => {
  it("pins PostgreSQL 16", () => {
    expect(compose).toContain("image: postgres:16-alpine");
  });

  describe.skipIf(!hasCompose)("container names", () => {
    it("derives a distinct name from each Compose project", () => {
      expect(containerName("project-a")).toBe("project-a-database");
      expect(containerName("project-b")).toBe("project-b-database");
    });

    it("keeps DATABASE_CONTAINER_NAME as an override", () => {
      expect(
        containerName("project-a", { DATABASE_CONTAINER_NAME: "explicit-database" }),
      ).toBe("explicit-database");
    });
  });
});
