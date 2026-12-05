import type { BuilderDraftState } from "./draft";
import { LAUNCH_OPTIONS } from "@dashboard/types";

/** Whether the draft says enough to launch: a repository to open or a prompt to build from. */
export function canLaunch(draft: BuilderDraftState): boolean {
  return (Boolean(draft.repo?.trim()) || Boolean(draft.prompt.trim()))
    && (draft.fallback.mode !== "custom" || draft.fallback.sequence.length > 0);
}

/**
 * The Launch Request body for a draft. Free text is trimmed, blanks become null, a VM-less draft
 * carries no memory, XFCE implies a VM, and a new mobile app implies React Native. With no draft
 * profile, the selected Modal Profile applies (unless that is "all"). `sandboxId` is the sandbox to
 * host the workspace; null launches a new one.
 */
export function launchRequestBody(
  draft: BuilderDraftState,
  selectedProfile: string,
  sandboxId: string | null = null,
): Record<string, unknown> {
  const repo = draft.repo?.trim() || null;
  const prompt = draft.prompt.trim();
  const effectiveVm = Boolean(draft.vm || draft.xfce);
  const effectiveMobile = !repo && draft.template === "nextjs" ? draft.mobile_app : false;
  const optionValues = Object.fromEntries(
    LAUNCH_OPTIONS.map((option) => [
      option.name,
      (draft as unknown as Record<string, unknown>)[option.name],
    ]),
  );
  return {
    ...optionValues,
    prompt,
    name: draft.name.trim() || null,
    repo,
    branch: repo && draft.branch.trim() ? draft.branch.trim() : null,
    template: draft.template,
    web_app: draft.web_app,
    grill_with_docs: draft.grill_with_docs,
    mobile_app: effectiveMobile,
    vm: effectiveVm,
    memory: effectiveVm ? draft.memory : null,
    testing: draft.testing,
    react_native: Boolean(draft.react_native || effectiveMobile),
    xfce_password: draft.xfce_password.trim() || null,
    profile: draft.profile || (selectedProfile !== "all" ? selectedProfile : null),
    sandbox_id: sandboxId,
    provider: draft.provider,
    model: draft.model,
    thought_level: draft.thought_level || null,
    fallback: draft.fallback,
  };
}
