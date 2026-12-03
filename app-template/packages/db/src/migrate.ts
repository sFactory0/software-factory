import fs from "node:fs";
import { fileURLToPath } from "node:url";
import { migrate } from "drizzle-orm/node-postgres/migrator";
import type { NodePgDatabase } from "drizzle-orm/node-postgres";
import { factoryTrackingTable, TRACKING_SCHEMA } from "./tracking.js";

export { factoryTrackingTable, TRACKING_SCHEMA };

/** A folder of migrations that ships with a factory package. */
export interface FactoryMigrationFolder {
  /**
   * Lowercase identifier of the package that owns the folder, for example
   * `db`. It names the folder's tracking table, so it must stay stable.
   */
  name: string;
  /** Absolute path of the migration folder. */
  folder: string;
}

/** The migrations this package ships: the `factory` schema itself. */
export const dbMigrations: FactoryMigrationFolder = {
  name: "db",
  folder: fileURLToPath(new URL("../migrations", import.meta.url)),
};

export interface RunMigrationsOptions {
  /**
   * Factory migration folders, applied in order before the project's. Defaults
   * to this package's own. Other factory packages that ship tables add theirs:
   * `[dbMigrations, authMigrations]`.
   */
  factoryMigrations?: FactoryMigrationFolder[];
  /** The project's own migration folder, applied last. Omit when it has none. */
  projectMigrationsFolder?: string;
}

const NAME_PATTERN = /^[a-z][a-z0-9_]*$/;

function requireFolder(folder: string, owner: string): void {
  if (!fs.existsSync(folder) || !fs.statSync(folder).isDirectory()) {
    throw new Error(`Migration folder for ${owner} not found: ${folder}`);
  }
}

/**
 * Applies the factory's migrations first and then the project's.
 *
 * Factory folders are tracked in `drizzle.__factory_<name>_migrations`, one
 * table per folder, and the project's in Drizzle's default
 * `drizzle.__drizzle_migrations`. The tracking tables stay out of `factory`
 * because Drizzle creates the tracking schema before the first migration runs,
 * and the first migration is what creates `factory`.
 *
 * Applying is idempotent: already-applied migrations are skipped.
 */
export async function runMigrations(
  db: NodePgDatabase<any>,
  options: RunMigrationsOptions = {},
): Promise<void> {
  const folders = options.factoryMigrations ?? [dbMigrations];

  const seen = new Set<string>();
  for (const { name, folder } of folders) {
    if (!NAME_PATTERN.test(name)) {
      throw new Error(
        `Invalid factory migration name "${name}": use lowercase letters, digits and underscores.`,
      );
    }
    if (seen.has(name)) {
      throw new Error(`Duplicate factory migration name "${name}".`);
    }
    seen.add(name);
    requireFolder(folder, `factory package "${name}"`);
  }
  if (options.projectMigrationsFolder) {
    requireFolder(options.projectMigrationsFolder, "the project");
  }

  for (const { name, folder } of folders) {
    await migrate(db, {
      migrationsFolder: folder,
      migrationsSchema: TRACKING_SCHEMA,
      migrationsTable: factoryTrackingTable(name),
    });
  }
  if (options.projectMigrationsFolder) {
    await migrate(db, { migrationsFolder: options.projectMigrationsFolder });
  }
}
