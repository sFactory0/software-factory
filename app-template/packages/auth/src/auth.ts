import { betterAuth } from "better-auth";
import { drizzleAdapter } from "better-auth/adapters/drizzle";
import { APIError, createAuthMiddleware } from "better-auth/api";
import { bearer } from "better-auth/plugins/bearer";
import { SIGNUP_CLOSED_MESSAGE, isSignupAllowed } from "./allowlist.js";
import { factoryTestUserPlugin } from "./factory-test-user.js";
import { authSchema } from "./schema.js";

/** The Local Environment URL, used when `NEXT_PUBLIC_APP_URL` is unset. */
export const DEFAULT_APP_URL = "http://localhost:3000";

// Signs nothing that matters: used only outside production, where a missing
// secret must not stop a clone from running, and while `next build` evaluates
// route modules without the runtime environment.
const DEVELOPMENT_SECRET = "development-insecure-secret-key-32chars!!";

export interface CreateAuthOptions {
  /** The project's Drizzle database, from `createDb(schema)`. */
  db: Parameters<typeof drizzleAdapter>[0];
  /**
   * The Better Auth Drizzle schema. Defaults to this package's `authSchema`,
   * whose tables live in `factory` and are created by this package's
   * `authMigrations`. Do not re-export these tables from the project's
   * `db/schema.ts`; keep that module for project tables and references only.
   */
  schema?: Record<string, unknown>;
  /** The environment to read; defaults to `process.env`. */
  env?: NodeJS.ProcessEnv;
}

function resolveSecret(env: NodeJS.ProcessEnv): string {
  const secret = env.BETTER_AUTH_SECRET?.trim();
  if (secret) return secret;
  if (env.NODE_ENV !== "production" || env.NEXT_PHASE === "phase-production-build") {
    return DEVELOPMENT_SECRET;
  }
  throw new Error(
    "BETTER_AUTH_SECRET is not set. Set it to a random string of at least 32 characters.",
  );
}

/**
 * Creates Better Auth on the Drizzle adapter with email and password sign-in.
 *
 * - `SIGNUP_ALLOWLIST` (comma-separated, case-insensitive) lists the emails
 *   that may sign up. An empty or missing list refuses every sign-up with
 *   HTTP 403 `Sign-up is closed`. The list is read on every sign-up, so a
 *   change needs no rebuild. It restricts sign-up only: an existing account
 *   can always sign in.
 * - `SIGNUP_OPEN=true` (opt-in, off by default) lets any email address sign
 *   up, and ignores `SIGNUP_ALLOWLIST` for sign-up.
 * - `BETTER_AUTH_SECRET` signs sessions. Outside production a development
 *   secret is used when it is unset; in production it is required.
 * - `NEXT_PUBLIC_APP_URL` is the public URL; it defaults to the Local
 *   Environment's.
 * - The Factory Test User ensure endpoint answers only in local development
 *   (ADR 0234) and refuses everywhere else; sign-up and sign-in do not change.
 */
export function createAuth({ db, schema = authSchema, env = process.env }: CreateAuthOptions) {
  const closed = () =>
    new APIError("FORBIDDEN", { message: SIGNUP_CLOSED_MESSAGE, code: "SIGNUP_CLOSED" });

  return betterAuth({
    secret: resolveSecret(env),
    baseURL: env.NEXT_PUBLIC_APP_URL?.trim() || DEFAULT_APP_URL,
    database: drizzleAdapter(db, { provider: "pg", schema }),
    emailAndPassword: { enabled: true },
    plugins: [bearer(), factoryTestUserPlugin({ env })],
    hooks: {
      // Refuse before the password is hashed or the email looked up, so a
      // closed sign-up also does not reveal which emails already have accounts.
      before: createAuthMiddleware(async (ctx) => {
        if (ctx.path === "/sign-up/email" && !isSignupAllowed(ctx.body?.email, env)) {
          throw closed();
        }
      }),
    },
    databaseHooks: {
      user: {
        create: {
          // The backstop for every other way a user can be created.
          before: async (user) => {
            if (!isSignupAllowed(user.email, env)) throw closed();
          },
        },
      },
    },
  });
}

export type Auth = ReturnType<typeof createAuth>;
