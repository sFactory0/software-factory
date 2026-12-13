import {
  DecisionSchema,
  DecisionsSchema,
  type Decision,
  type DecisionKind,
  type DecisionState,
} from "@dashboard/types";
import { extractApiError } from "@/lib/format";

export async function fetchDecisions(
  filters: { state?: DecisionState; repo?: string; kind?: DecisionKind } = {},
  signal?: AbortSignal,
): Promise<Decision[]> {
  const params = new URLSearchParams();
  if (filters.state) params.set("state", filters.state);
  if (filters.repo) params.set("repo", filters.repo);
  if (filters.kind) params.set("kind", filters.kind);
  const query = params.toString();
  const response = await fetch(`/api/decisions${query ? `?${query}` : ""}`, {
    cache: "no-store",
    signal,
  });
  if (!response.ok) throw new Error((await extractApiError(response)).message);
  return DecisionsSchema.parse(await response.json());
}

export async function answerDecision(
  id: string,
  payload: { decision: "approved" | "declined"; expected_sha256: string; note?: string },
): Promise<Decision> {
  const response = await fetch(`/api/decisions/${encodeURIComponent(id)}/answer`, {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify(payload),
  });
  if (!response.ok) throw new Error((await extractApiError(response)).message);
  return DecisionSchema.parse(await response.json());
}
