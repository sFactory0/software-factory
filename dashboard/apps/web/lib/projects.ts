import {
  AdoptionPreviewSchema,
  AdoptProjectSkillSchema,
  DecisionSchema,
  LaunchAcceptedResponseSchema,
  ProjectDetailSchema,
  ProjectDetectionSchema,
  ProjectProvisionResultSchema,
  ProjectSchema,
  ProjectsSchema,
  ProjectStatusSchema,
  ProjectWorkflowSchema,
  type AdoptionPreview,
  type AdoptProjectSkill,
  type Decision,
  type LaunchAcceptedResponse,
  type Project,
  type ProjectDetail,
  type ProjectDetection,
  type ProjectProvisionResult,
  type ProjectStatus,
  type ProjectWorkflow,
} from "@dashboard/types";
import { extractApiError } from "@/lib/format";

/** The declared Project Adoption Workflow that the page and the skill both follow. */
export async function fetchProjectWorkflow(signal?: AbortSignal): Promise<ProjectWorkflow> {
  const response = await fetch("/api/projects/workflow", { cache: "no-store", signal });
  if (!response.ok) throw new Error((await extractApiError(response)).message);
  return ProjectWorkflowSchema.parse(await response.json());
}

/** The packaged `adopt-project` skill, read-only, from the same file the sandboxes receive. */
export async function fetchAdoptProjectSkill(signal?: AbortSignal): Promise<AdoptProjectSkill> {
  const response = await fetch("/api/projects/skill", { cache: "no-store", signal });
  if (!response.ok) throw new Error((await extractApiError(response)).message);
  return AdoptProjectSkillSchema.parse(await response.json());
}

export async function createAbsorptionProposalDecision(repo: string, proposalId: string): Promise<Decision> {
  const response = await fetch("/api/decisions", {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({ kind: "absorption-proposal", repo, proposal_id: proposalId }),
  });
  if (!response.ok) throw new Error((await extractApiError(response)).message);
  return DecisionSchema.parse(await response.json());
}

export async function approveAbsorptionDecision(decisionId: string, expectedSha256: string): Promise<Decision> {
  const response = await fetch(`/api/decisions/${encodeURIComponent(decisionId)}/answer`, {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({ decision: "approved", expected_sha256: expectedSha256 }),
  });
  if (!response.ok) throw new Error((await extractApiError(response)).message);
  return DecisionSchema.parse(await response.json());
}

export async function declineProjectComparisonProposal(
  repo: string,
  proposalId: string,
): Promise<{ recorded: boolean; status: string }> {
  const response = await fetch(
    `/api/projects/${encodeURIComponent(repo)}/comparison/${encodeURIComponent(proposalId)}/decision`,
    {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ decision: "declined" }),
    },
  );
  if (!response.ok) throw new Error((await extractApiError(response)).message);
  return (await response.json()) as { recorded: boolean; status: string };
}

export async function fileProjectComparisonProposal(
  repo: string,
  proposalId: string,
  decisionId: string,
  expectedSha256: string,
): Promise<{ issue_url: string; recorded: boolean }> {
  const response = await fetch(
    `/api/projects/${encodeURIComponent(repo)}/comparison/${encodeURIComponent(proposalId)}/file`,
    {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ decision_id: decisionId, confirm: expectedSha256 }),
    },
  );
  if (!response.ok) throw new Error((await extractApiError(response)).message);
  return (await response.json()) as { issue_url: string; recorded: boolean };
}

export async function importProjectRecords(): Promise<{
  imported: number;
  skipped: number;
  conflicts: string[];
}> {
  const response = await fetch("/api/project-records/import", { method: "POST" });
  if (!response.ok) throw new Error((await extractApiError(response)).message);
  return (await response.json()) as { imported: number; skipped: number; conflicts: string[] };
}

/** The connected Factory Projects as the Factory Backend serves them (`GET /api/projects`, ADR 0158). */
export async function fetchProjects(signal?: AbortSignal): Promise<Project[]> {
  const response = await fetch("/api/projects", { cache: "no-store", signal });
  if (!response.ok) throw new Error((await extractApiError(response)).message);
  return ProjectsSchema.parse(await response.json());
}

export async function connectProject(repo: string): Promise<Project> {
  const response = await fetch("/api/projects/connect", {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({ repo }),
  });
  if (!response.ok) throw new Error((await extractApiError(response)).message);
  return ProjectSchema.parse(await response.json());
}

export async function fetchProjectDetail(repo: string, signal?: AbortSignal): Promise<ProjectDetail> {
  const response = await fetch(`/api/projects/${encodeURIComponent(repo)}/detail`, {
    cache: "no-store",
    signal,
  });
  if (!response.ok) throw new Error((await extractApiError(response)).message);
  return ProjectDetailSchema.parse(await response.json());
}

export async function fetchProjectStatus(repo: string, signal?: AbortSignal): Promise<ProjectStatus> {
  const response = await fetch(`/api/projects/${encodeURIComponent(repo)}/status`, {
    cache: "no-store",
    signal,
  });
  if (!response.ok) throw new Error((await extractApiError(response)).message);
  return ProjectStatusSchema.parse(await response.json());
}

export async function detectProjectFeatures(repo: string): Promise<ProjectDetection> {
  const response = await fetch(`/api/projects/${encodeURIComponent(repo)}/detect`, {
    method: "POST",
  });
  if (!response.ok) throw new Error((await extractApiError(response)).message);
  return ProjectDetectionSchema.parse(await response.json());
}

export async function previewProjectAdoption(
  repo: string,
  payload: {
    features: string[];
    signup_emails?: string[];
    signup_open?: boolean;
    title?: string;
    detection?: ProjectDetection | null;
  },
): Promise<AdoptionPreview> {
  const response = await fetch(`/api/projects/${encodeURIComponent(repo)}/decisions/preview`, {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify(payload),
  });
  if (!response.ok) throw new Error((await extractApiError(response)).message);
  return AdoptionPreviewSchema.parse(await response.json());
}

export async function createProjectDecision(
  repo: string,
  payload: {
    features: string[];
    signup_emails?: string[];
    signup_open?: boolean;
    title?: string;
    detection?: ProjectDetection | null;
  },
): Promise<Decision> {
  const response = await fetch(`/api/projects/${encodeURIComponent(repo)}/decisions`, {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify(payload),
  });
  if (!response.ok) throw new Error((await extractApiError(response)).message);
  return DecisionSchema.parse(await response.json());
}

export async function provisionProject(
  repo: string,
  payload: {
    decision_id: string;
    expected_sha256?: string;
    overwrite?: boolean;
    rotate_auth_secret?: boolean;
  },
): Promise<ProjectProvisionResult> {
  const response = await fetch(`/api/projects/${encodeURIComponent(repo)}/provision`, {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify(payload),
  });
  if (!response.ok) throw new Error((await extractApiError(response)).message);
  return ProjectProvisionResultSchema.parse(await response.json());
}

export async function launchProjectIntegration(
  repo: string,
  payload: {
    decision_id: string;
    branch?: string;
    profile?: string;
    sandbox_id?: string;
    provider?: string;
    model?: string;
    thought_level?: string;
  },
): Promise<LaunchAcceptedResponse> {
  const response = await fetch(`/api/projects/${encodeURIComponent(repo)}/launch-integration`, {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify(payload),
  });
  if (!response.ok) throw new Error((await extractApiError(response)).message);
  return LaunchAcceptedResponseSchema.parse(await response.json());
}
