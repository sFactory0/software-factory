import fs from "node:fs";
import path from "node:path";
import { describe, expect, it } from "vitest";
import { DB_MIGRATION_COUNT } from "../src/migration-count.js";

const SRC = path.join(import.meta.dirname, "../src");
const MIGRATIONS = path.join(import.meta.dirname, "../migrations");

describe("DB_MIGRATION_COUNT", () => {
  it("equals the number of migrations in migrations/, so a new migration cannot ship without it", () => {
    const folders = fs
      .readdirSync(MIGRATIONS)
      .filter((entry) => fs.existsSync(path.join(MIGRATIONS, entry, "migration.sql")));
    expect(
      DB_MIGRATION_COUNT,
      "update DB_MIGRATION_COUNT in src/migration-count.ts to the number of folders in migrations/",
    ).toBe(folders.length);
  });
});

/** The relative modules `file` imports, as paths under src/. */
function localImports(file: string): string[] {
  const text = fs.readFileSync(path.join(SRC, file), "utf8");
  return [...text.matchAll(/(?:from\s+|import\s+)"\.\/([\w-]+)\.js"/g)].map((m) => `${m[1]}.ts`);
}

describe("the health check stays bundler-safe", () => {
  // A route that imports databaseCheck is bundled. `new URL("../migrations", import.meta.url)`
  // in migrate.ts makes Turbopack fail ("Can't resolve '../migrations'"), and once
  // bundled it no longer points into the package.
  it("client.ts reaches neither migrate.ts nor import.meta.url", () => {
    const seen = new Set<string>();
    const queue = ["client.ts"];
    while (queue.length > 0) {
      const file = queue.pop()!;
      if (seen.has(file)) continue;
      seen.add(file);
      expect(file, "client.ts must not import migrate.ts, directly or not").not.toBe("migrate.ts");
      const code = fs.readFileSync(path.join(SRC, file), "utf8").replace(/\/\/.*$|\/\*[\s\S]*?\*\//gm, "");
      expect(code, `${file} must not use import.meta`).not.toContain("import.meta");
      queue.push(...localImports(file));
    }
    expect(seen).toContain("migration-count.ts");
  });
});
