// The names of the migration tracking tables. This module imports nothing, so
// the health check can use it without pulling the migration runner (and its
// `import.meta.url` folder path) into a bundled route.

/** The schema that holds every tracking table. It is never `factory`. */
export const TRACKING_SCHEMA = "drizzle";

/** Each factory folder is tracked in its own table, `drizzle.__factory_<name>_migrations`. */
export function factoryTrackingTable(name: string): string {
  return `__factory_${name}_migrations`;
}
