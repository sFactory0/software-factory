// Project-owned Drizzle Kit configuration for the project's own tables.
import { resolveDatabaseConfig } from "@repo/db";
import { defineConfig } from "drizzle-kit";

const { connectionString } = resolveDatabaseConfig();

export default defineConfig({
  schema: "./db/schema.ts",
  out: "./drizzle",
  dialect: "postgresql",
  dbCredentials: {
    url: connectionString,
  },
});
