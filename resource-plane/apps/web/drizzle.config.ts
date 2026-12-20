import { defineConfig } from "drizzle-kit";
import { DEFAULT_POSTGRES_PORT, SYSTEM_DATABASE_NAME } from "./lib/runtime-constants";

export default defineConfig({
  schema: "./db/schema.ts",
  out: "./drizzle",
  dialect: "postgresql",
  dbCredentials: {
    url: process.env.DATABASE_URL || `postgres://postgres:postgres@localhost:${DEFAULT_POSTGRES_PORT}/${SYSTEM_DATABASE_NAME}`,
  },
});
