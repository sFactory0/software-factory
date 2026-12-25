import { basicHeader } from "./basic-auth";

/** A refusal from the Secrets Store API, carrying its status and, for a stale write, the current revision. */
export class StoreError extends Error {
  readonly status: number;
  readonly currentRevision: number | null;

  constructor(status: number, message: string, currentRevision: number | null) {
    super(message);
    this.name = "StoreError";
    this.status = status;
    this.currentRevision = currentRevision;
  }
}

export interface StoreSettings {
  origin: string;
  publicOrigin: string;
  authorization: string;
}

type Environment = Record<string, string | undefined>;

/** Reads the host API origin and the operator login. A missing value fails closed, naming what to set. */
export function storeSettings(environment: Environment = process.env): StoreSettings {
  const origin = environment.SECRETS_API_ORIGIN;
  const publicOrigin = environment.SECRETS_API_PUBLIC_ORIGIN;
  const user = environment.WEB_UI_USERNAME;
  const pass = environment.WEB_UI_PASSWORD;
  if (!origin || !publicOrigin) {
    throw new StoreError(500, "SECRETS_API_ORIGIN and SECRETS_API_PUBLIC_ORIGIN must be set.", null);
  }
  if (!user || !pass) {
    throw new StoreError(500, "WEB_UI_USERNAME and WEB_UI_PASSWORD must be set.", null);
  }
  return {
    origin: origin.replace(/\/+$/, ""),
    publicOrigin: publicOrigin.replace(/\/+$/, ""),
    authorization: basicHeader(user, pass),
  };
}

export interface StoreRequest {
  method?: "GET" | "POST" | "PUT" | "DELETE";
  body?: unknown;
  query?: Record<string, string | number>;
}

export interface StoreOptions {
  fetchImpl?: typeof fetch;
  environment?: Environment;
}

export async function storeRequest<T>(path: string, request: StoreRequest = {}, options: StoreOptions = {}): Promise<T> {
  const settings = storeSettings(options.environment ?? process.env);
  const url = new URL(`${settings.origin}${path}`);
  for (const [key, value] of Object.entries(request.query ?? {})) {
    url.searchParams.set(key, String(value));
  }
  const headers: Record<string, string> = {
    Authorization: settings.authorization,
    Accept: "application/json",
  };
  if (request.body !== undefined) {
    headers["Content-Type"] = "application/json";
  }
  const fetchImpl = options.fetchImpl ?? fetch;
  const response = await fetchImpl(url, {
    method: request.method ?? "GET",
    headers,
    body: request.body === undefined ? undefined : JSON.stringify(request.body),
    cache: "no-store",
  });
  if (!response.ok) {
    let message = `The Secrets Store API answered ${response.status}.`;
    let currentRevision: number | null = null;
    try {
      const data = (await response.json()) as { detail?: unknown; current_revision?: unknown };
      if (typeof data.detail === "string") {
        message = data.detail;
      }
      if (typeof data.current_revision === "number") {
        currentRevision = data.current_revision;
      }
    } catch {
      // A refusal without a JSON body keeps the status-only message.
    }
    throw new StoreError(response.status, message, currentRevision);
  }
  return (await response.json()) as T;
}
