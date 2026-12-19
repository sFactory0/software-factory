import type { z } from "zod";
import { extractApiError } from "@/lib/format";
import {
  EligibilityResponseSchema,
  ModalImportReportSchema,
  ProviderAccountSchema,
  SignInAccountsResponseSchema,
  type EligibilitySignIn,
  type ModalImportReport,
  type ProviderAccount,
  type SignInAccountsResponse,
} from "./types";

export const SIGN_IN_ACCOUNTS_PATH = "/api/sign-in-accounts";
export const ELIGIBILITY_PATH = "/api/sign-ins/eligibility";

export type RequestFn = (input: string, init?: RequestInit) => Promise<Response>;

/** Every Sign-in route of spec section 9. Mutations resolve when the backend accepts them; callers reload the list. */
export interface SignInApi {
  /** The accounts of one Provider (`?provider=`), or of every Provider when no Provider is given. */
  list(provider?: string, signal?: AbortSignal): Promise<SignInAccountsResponse>;
  eligibility(provider: string, signal?: AbortSignal): Promise<EligibilitySignIn[]>;
  /** Creates the card with its first Sign-in (unsigned) and returns the new card. */
  createAccount(provider: string, name: string): Promise<ProviderAccount>;
  renameAccount(accountId: string, name: string): Promise<void>;
  setPrimary(accountId: string): Promise<void>;
  removeAccount(accountId: string): Promise<void>;
  addSignIn(accountId: string): Promise<void>;
  renameSignIn(signInId: string, name: string): Promise<void>;
  removeSignIn(signInId: string): Promise<void>;
  beginLogin(signInId: string): Promise<void>;
  pollLogin(signInId: string): Promise<void>;
  submitCode(signInId: string, code: string): Promise<void>;
  cancelLogin(signInId: string): Promise<void>;
  saveKey(signInId: string, key: string): Promise<void>;
  check(signInId: string): Promise<void>;
  recover(signInId: string): Promise<void>;
  /** Imports saved logins from the configured Modal working volumes once (spec section 15); names and counts only. */
  importModalVolumes(): Promise<ModalImportReport>;
}

const json = (method: string, body: unknown): RequestInit => ({
  method,
  headers: { "Content-Type": "application/json" },
  body: JSON.stringify(body),
});

const UNREADABLE = "The Factory Host sent a Sign-in answer this dashboard cannot read.";

/** The body as the schema describes it. A malformed answer throws a plain message, never a schema dump. */
function readable<T extends z.ZodType>(schema: T, body: unknown): z.infer<T> {
  const result = schema.safeParse(body);
  if (!result.success) throw new Error(UNREADABLE);
  return result.data;
}

/** A failed response throws the backend's message: its 400, 404 or 409 `detail`. */
export function createSignInApi(request: RequestFn = (input, init) => fetch(input, init)): SignInApi {
  async function send(path: string, init: RequestInit = {}): Promise<Response> {
    const response = await request(path, { cache: "no-store", ...init });
    if (!response.ok) throw new Error((await extractApiError(response)).message);
    return response;
  }
  const account = (accountId: string) => `${SIGN_IN_ACCOUNTS_PATH}/${encodeURIComponent(accountId)}`;
  const signIn = (signInId: string) => `${SIGN_IN_ACCOUNTS_PATH}/sign-ins/${encodeURIComponent(signInId)}`;

  return {
    async list(provider, signal) {
      const query = provider ? `?${new URLSearchParams({ provider })}` : "";
      const response = await send(`${SIGN_IN_ACCOUNTS_PATH}${query}`, { signal });
      return readable(SignInAccountsResponseSchema, await response.json());
    },
    async eligibility(provider, signal) {
      const response = await send(`${ELIGIBILITY_PATH}?${new URLSearchParams({ provider })}`, { signal });
      return readable(EligibilityResponseSchema, await response.json()).sign_ins;
    },
    async createAccount(provider, name) {
      const response = await send(SIGN_IN_ACCOUNTS_PATH, json("POST", { provider, name }));
      return readable(ProviderAccountSchema, await response.json());
    },
    async renameAccount(accountId, name) {
      await send(account(accountId), json("PATCH", { name }));
    },
    async setPrimary(accountId) {
      await send(`${account(accountId)}/primary`, { method: "POST" });
    },
    async removeAccount(accountId) {
      await send(account(accountId), { method: "DELETE" });
    },
    async addSignIn(accountId) {
      await send(`${account(accountId)}/sign-ins`, { method: "POST" });
    },
    async renameSignIn(signInId, name) {
      await send(signIn(signInId), json("PATCH", { name }));
    },
    async removeSignIn(signInId) {
      await send(signIn(signInId), { method: "DELETE" });
    },
    async beginLogin(signInId) {
      await send(`${signIn(signInId)}/login`, { method: "POST" });
    },
    async pollLogin(signInId) {
      await send(`${signIn(signInId)}/login`);
    },
    async submitCode(signInId, code) {
      await send(`${signIn(signInId)}/login/code`, json("POST", { code }));
    },
    async cancelLogin(signInId) {
      await send(`${signIn(signInId)}/login`, { method: "DELETE" });
    },
    async saveKey(signInId, key) {
      await send(`${signIn(signInId)}/credentials`, json("PUT", { key }));
    },
    async check(signInId) {
      await send(`${signIn(signInId)}/check`, { method: "POST" });
    },
    async recover(signInId) {
      await send(`${signIn(signInId)}/recover`, { method: "POST" });
    },
    async importModalVolumes() {
      const response = await send(`${SIGN_IN_ACCOUNTS_PATH}/import-modal-volumes`, { method: "POST" });
      return readable(ModalImportReportSchema, await response.json());
    },
  };
}
