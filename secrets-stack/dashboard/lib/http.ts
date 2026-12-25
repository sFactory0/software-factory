import { InputError } from "./names";
import { StoreError } from "./store-client";

/** A JSON response that the browser and every cache must not keep. Used for anything carrying a value or a key. */
export function sensitiveJson(body: unknown, status = 200): Response {
  return Response.json(body, { status, headers: { "Cache-Control": "no-store" } });
}

export function json(body: unknown, status = 200): Response {
  return Response.json(body, { status });
}

/** Maps an error to a response. Store refusals keep their status; input errors are 400; anything else is 502. */
export function errorResponse(error: unknown): Response {
  if (error instanceof InputError) {
    return sensitiveJson({ detail: error.message }, 400);
  }
  if (error instanceof StoreError) {
    const body: Record<string, unknown> = { detail: error.message };
    if (error.currentRevision !== null) {
      body.current_revision = error.currentRevision;
    }
    return sensitiveJson(body, error.status);
  }
  return sensitiveJson({ detail: "The Secrets Store API is not reachable." }, 502);
}

/** Reads a JSON object body. Anything else is an input error, not a crash. */
export async function readObject(request: Request): Promise<Record<string, unknown>> {
  let parsed: unknown;
  try {
    parsed = await request.json();
  } catch {
    throw new InputError("The request body must be JSON.");
  }
  if (typeof parsed !== "object" || parsed === null || Array.isArray(parsed)) {
    throw new InputError("The request body must be a JSON object.");
  }
  return parsed as Record<string, unknown>;
}

export function requireString(body: Record<string, unknown>, key: string, maxLength: number): string {
  const value = body[key];
  if (typeof value !== "string" || value.length > maxLength) {
    throw new InputError(`${key} must be a string of at most ${maxLength} characters.`);
  }
  return value;
}

/** A revision the caller read; null means the record must not exist yet. */
export function optionalRevision(body: Record<string, unknown>, key: string): number | null {
  const value = body[key];
  if (value === null || value === undefined) {
    return null;
  }
  if (typeof value !== "number" || !Number.isInteger(value) || value < 1) {
    throw new InputError(`${key} must be a revision number.`);
  }
  return value;
}

export function revisionFromQuery(request: Request): number {
  const raw = new URL(request.url).searchParams.get("expected_revision");
  const value = raw === null ? Number.NaN : Number(raw);
  if (!Number.isInteger(value) || value < 1) {
    throw new InputError("expected_revision must be a revision number.");
  }
  return value;
}
