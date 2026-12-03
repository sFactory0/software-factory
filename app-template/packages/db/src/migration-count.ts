// The number of migrations this package ships in `migrations/`, for the health
// check. It is a constant, not a read of the folder: a route that imports
// `databaseCheck` is bundled, and a bundler cannot follow (or later find) the
// folder. This module must not import `migrate.ts` or use `import.meta.url`.
// `tests/migration-count.test.ts` fails when the number of folders in
// `migrations/` differs from it: update it when you run `pnpm db:generate`.

export const DB_MIGRATION_COUNT = 1;
