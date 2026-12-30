import {
  SkillsViewSchema,
  type SkillsCommitRequest,
  type SkillsView,
} from "@dashboard/types";

export const SKILLS_PATH = "/api/skills";
export const SKILLS_COMMIT_PATH = "/api/skills/commit";

export class SkillsApiError extends Error {
  status: number;
  code?: string;
  errors: string[];

  constructor(message: string, options: { status: number; code?: string; errors?: string[] }) {
    super(message);
    this.name = "SkillsApiError";
    this.status = options.status;
    this.code = options.code;
    this.errors = options.errors ?? [];
  }
}

async function failure(response: Response): Promise<SkillsApiError> {
  const fallback = `The Shared Agent Skills request failed (HTTP ${response.status}).`;
  try {
    const body = (await response.json()) as { detail?: unknown };
    const detail = body?.detail;
    if (typeof detail === "string" && detail.trim()) {
      return new SkillsApiError(detail, { status: response.status });
    }
    if (detail && typeof detail === "object") {
      const typed = detail as { message?: unknown; code?: unknown; errors?: unknown };
      const message = typeof typed.message === "string" && typed.message.trim() ? typed.message : fallback;
      const code = typeof typed.code === "string" ? typed.code : undefined;
      const errors = Array.isArray(typed.errors)
        ? typed.errors.filter((item): item is string => typeof item === "string")
        : [];
      return new SkillsApiError(message, { status: response.status, code, errors });
    }
  } catch {
    // The error body was not JSON; use the status fallback.
  }
  return new SkillsApiError(fallback, { status: response.status });
}

async function parseResponse(response: Response): Promise<SkillsView> {
  if (!response.ok) throw await failure(response);
  try {
    return SkillsViewSchema.parse(await response.json());
  } catch (error) {
    if (error instanceof SkillsApiError) throw error;
    throw new Error("The Shared Agent Skills response was malformed.");
  }
}

export const skillsApi = {
  load: async (signal?: AbortSignal): Promise<SkillsView> => {
    const response = await fetch(SKILLS_PATH, { cache: "no-store", signal });
    return parseResponse(response);
  },
  commit: async (request: SkillsCommitRequest, signal?: AbortSignal): Promise<SkillsView> => {
    const response = await fetch(SKILLS_COMMIT_PATH, {
      method: "POST",
      cache: "no-store",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify(request),
      signal,
    });
    return parseResponse(response);
  },
};

export type SkillsApi = typeof skillsApi;
