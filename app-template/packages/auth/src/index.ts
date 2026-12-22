export { createAuth, DEFAULT_APP_URL } from "./auth.js";
export type { Auth, CreateAuthOptions } from "./auth.js";
export { toNextJsHandler } from "better-auth/next-js";
export {
  SIGNUP_CLOSED_MESSAGE,
  isSignupAllowed,
  isSignupOpen,
  parseSignupAllowlist,
} from "./allowlist.js";
export { authMigrations } from "./migrate.js";
export {
  FACTORY_TEST_USER_ID,
  ensureFactoryTestUser,
  factoryTestUserPlugin,
} from "./factory-test-user.js";
export type { FactoryTestUserIdentity, FactoryTestUserRecord } from "./factory-test-user.js";
export {
  account,
  authSchema,
  factory,
  session,
  user,
  verification,
} from "./schema.js";
