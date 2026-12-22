import type { BetterAuthOptions, BetterAuthPlugin, DBAdapter } from "better-auth";
import { APIError, createAuthEndpoint } from "better-auth/api";
import { hashPassword, verifyPassword } from "better-auth/crypto";
import type { Auth } from "./auth.js";

/**
 * The Factory Test User (ADR 0234): one fixed identity that local development
 * signs in as. Its user row keeps this ID, so a new email or password edits the
 * same row and project rows that refer to it survive.
 */
export const FACTORY_TEST_USER_ID = "factory-test-user";

// Better Auth's default password limits, which `createAuth` does not change.
const PASSWORD_MIN_LENGTH = 8;
const PASSWORD_MAX_LENGTH = 128;

const LOCAL_NODE_ENVS = new Set(["development", "test"]);
const LOOPBACK_HOSTNAMES = new Set(["localhost", "127.0.0.1", "[::1]"]);
const EMAIL_SHAPE = /^[^\s@]+@[^\s@]+$/;
const CONTROL_CHARACTERS = /[\u0000-\u001f\u007f]/;

export interface FactoryTestUserIdentity {
  email: string;
  name: string;
  password: string;
}

export interface FactoryTestUserRecord {
  id: string;
  /** The email as stored: trimmed and lowercased. */
  email: string;
  name: string;
  /**
   * `unchanged` means the row already matched: nothing was written and no
   * session was revoked. `updated` covers a new name, email or password.
   */
  status: "created" | "updated" | "unchanged";
}

interface UserRow {
  id: string;
  name: string;
  email: string;
}

interface AccountRow {
  id: string;
  password: string | null;
}

function isLoopbackUrl(value: string): boolean {
  try {
    return LOOPBACK_HOSTNAMES.has(new URL(value).hostname);
  } catch {
    return false;
  }
}

/**
 * Fails closed. The identity is ensured only when `NODE_ENV` is `development`
 * or `test` and both the configured base URL and, for an HTTP call, the request
 * host are loopback. Staging and production never pass.
 */
function assertLocal(env: NodeJS.ProcessEnv, baseURL: string, requestUrl?: string): void {
  const local =
    LOCAL_NODE_ENVS.has(env.NODE_ENV ?? "") &&
    isLoopbackUrl(baseURL) &&
    (requestUrl === undefined || isLoopbackUrl(requestUrl));
  if (!local) {
    throw new APIError("FORBIDDEN", {
      code: "FACTORY_TEST_USER_NOT_LOCAL",
      message:
        "The Factory Test User is ensured only in local development: NODE_ENV must be development or test, and the app must be served from localhost.",
    });
  }
}

function readIdentity(input: unknown): FactoryTestUserIdentity {
  const fields = typeof input === "object" && input !== null ? (input as Record<string, unknown>) : {};
  const { email, name, password } = fields;
  const invalid = () =>
    new APIError("BAD_REQUEST", {
      code: "FACTORY_TEST_USER_INVALID",
      message: `The Factory Test User needs an email address, a name, and a password of ${PASSWORD_MIN_LENGTH} to ${PASSWORD_MAX_LENGTH} characters with no control characters.`,
    });
  if (typeof email !== "string" || typeof name !== "string" || typeof password !== "string") throw invalid();
  const normalizedEmail = email.trim().toLowerCase();
  const trimmedName = name.trim();
  if (!EMAIL_SHAPE.test(normalizedEmail) || !trimmedName) throw invalid();
  // The password is never trimmed: its spaces are part of it.
  if (password.length < PASSWORD_MIN_LENGTH || password.length > PASSWORD_MAX_LENGTH) throw invalid();
  if (CONTROL_CHARACTERS.test(password)) throw invalid();
  return { email: normalizedEmail, name: trimmedName, password };
}

/**
 * Makes the row with `FACTORY_TEST_USER_ID` match `identity`. Reconciliation is
 * by ID, never by email. The email must not belong to a different user.
 *
 * It writes through Better Auth's database adapter, not its internal adapter,
 * so the sign-up hooks of `createAuth` do not apply: this is not a sign-up, and
 * the local-only gate protects it. The password hash is the default Better Auth
 * uses (`createAuth` configures no custom hasher), so sign-in verifies it as
 * usual. Sessions are revoked in the database; `createAuth` configures no
 * secondary session storage, so there is no cache to clear.
 */
async function reconcile<Options extends BetterAuthOptions>(
  adapter: DBAdapter<Options>,
  identity: FactoryTestUserIdentity,
): Promise<FactoryTestUserRecord> {
  const { email, name } = identity;
  const record = (status: FactoryTestUserRecord["status"]): FactoryTestUserRecord => ({
    id: FACTORY_TEST_USER_ID,
    email,
    name,
    status,
  });

  const current = await adapter.findOne<UserRow>({
    model: "user",
    where: [{ field: "id", value: FACTORY_TEST_USER_ID }],
  });
  const owner = await adapter.findOne<UserRow>({
    model: "user",
    where: [{ field: "email", value: email }],
  });
  if (owner && owner.id !== FACTORY_TEST_USER_ID) {
    throw new APIError("CONFLICT", {
      code: "FACTORY_TEST_USER_EMAIL_TAKEN",
      message:
        "That email already belongs to another account, so the Factory Test User was not changed. Ensure never takes over an account: choose a different Factory Test User email.",
    });
  }

  const now = new Date();
  if (!current) {
    await adapter.create({
      model: "user",
      forceAllowId: true,
      data: { id: FACTORY_TEST_USER_ID, name, email, emailVerified: false, createdAt: now, updatedAt: now },
    });
    await createCredential(adapter, identity, now);
    return record("created");
  }

  const credential = await adapter.findOne<AccountRow>({
    model: "account",
    where: [
      { field: "userId", value: FACTORY_TEST_USER_ID },
      { field: "providerId", value: "credential" },
    ],
  });
  const emailChanged = current.email !== email;
  const nameChanged = current.name !== name;
  const passwordMatches = credential?.password
    ? await verifyPassword({ hash: credential.password, password: identity.password })
    : false;
  // A new email or password is a credential change and revokes the old
  // sessions. A new name alone is not, and an unchanged row revokes nothing.
  const credentialChanged = emailChanged || !passwordMatches;

  if (emailChanged || nameChanged) {
    await adapter.update({
      model: "user",
      where: [{ field: "id", value: FACTORY_TEST_USER_ID }],
      update: { email, name, updatedAt: now },
    });
  }
  if (!credential) {
    // A failed earlier run can leave the user row without its password: repair it.
    await createCredential(adapter, identity, now);
  } else if (!passwordMatches) {
    await adapter.update({
      model: "account",
      where: [{ field: "id", value: credential.id }],
      update: { password: await hashPassword(identity.password), updatedAt: now },
    });
  }
  if (credentialChanged) {
    await adapter.deleteMany({
      model: "session",
      where: [{ field: "userId", value: FACTORY_TEST_USER_ID }],
    });
  }
  return record(credentialChanged || nameChanged ? "updated" : "unchanged");
}

async function createCredential<Options extends BetterAuthOptions>(
  adapter: DBAdapter<Options>,
  identity: FactoryTestUserIdentity,
  now: Date,
): Promise<void> {
  await adapter.create({
    model: "account",
    data: {
      accountId: FACTORY_TEST_USER_ID,
      providerId: "credential",
      userId: FACTORY_TEST_USER_ID,
      password: await hashPassword(identity.password),
      createdAt: now,
      updatedAt: now,
    },
  });
}

/**
 * The ensure capability as a Better Auth plugin, served by the existing auth
 * route (`POST /api/auth/factory-test-user/ensure`, body `{ email, name,
 * password }`). It refuses outside local development and never returns the
 * password. Pass the same `env` that `createAuth` received.
 */
export function factoryTestUserPlugin(options: { env?: NodeJS.ProcessEnv } = {}): BetterAuthPlugin {
  const env = options.env ?? process.env;
  return {
    id: "factory-test-user",
    endpoints: {
      ensureFactoryTestUser: createAuthEndpoint(
        "/factory-test-user/ensure",
        { method: "POST" },
        async (ctx) => {
          assertLocal(env, ctx.context.baseURL, ctx.request?.url);
          return reconcile(ctx.context.adapter, readIdentity(ctx.body));
        },
      ),
    },
  };
}

/**
 * Ensures the Factory Test User on `auth` in-process: creates it when absent,
 * otherwise updates that one row. It refuses (and touches nothing) unless the
 * environment is local, and it throws `APIError` with the codes
 * `FACTORY_TEST_USER_NOT_LOCAL` (403), `FACTORY_TEST_USER_INVALID` (400) or
 * `FACTORY_TEST_USER_EMAIL_TAKEN` (409). Pass the same `env` as `createAuth`.
 */
export async function ensureFactoryTestUser(
  auth: Auth,
  identity: FactoryTestUserIdentity,
  options: { env?: NodeJS.ProcessEnv } = {},
): Promise<FactoryTestUserRecord> {
  const context = await auth.$context;
  assertLocal(options.env ?? process.env, context.baseURL);
  return reconcile(context.adapter, readIdentity(identity));
}
