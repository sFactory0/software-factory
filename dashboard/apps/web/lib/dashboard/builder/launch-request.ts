import type { BuilderDraftState } from "./draft";

/** Whether the draft says enough to launch: a repository to open or a prompt to build from. */
export function canLaunch(draft: BuilderDraftState): boolean {
  return Boolean(draft.repo?.trim()) || Boolean(draft.prompt.trim());
}

/**
 * The Launch Request body for a draft. Free text is trimmed, blanks become null, a VM-less draft
 * carries no memory, XFCE implies a VM, and a new mobile app implies React Native. With no draft
 * profile, the selected Modal Profile applies (unless that is "all"). `sandboxId` is the sandbox to
 * host the workspace; null launches a new one.
 */
export function launchRequestBody(draft: BuilderDraftState, selectedProfile: string, sandboxId: string | null = null) {
  const repo = draft.repo?.trim() || null;
  const prompt = draft.prompt.trim();
  const effectiveVm = Boolean(draft.vm || draft.xfce);
  const effectiveMobile = !repo && draft.template === "nextjs" ? draft.mobile_app : false;
  return {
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
    full_clone: draft.full_clone,
    t3: draft.t3,
    no_t3_persist: draft.no_t3_persist,
    t3_usage_volume: draft.t3_usage_volume.trim() || "t3code-usage-v1",
    t3_port: draft.t3_port,
    t3_ssh_host: draft.t3_ssh_host.trim() || null,
    metro_port: draft.metro_port,
    modal: draft.modal,
    sops: draft.sops,
    browser: draft.browser,
    react_native: Boolean(draft.react_native || effectiveMobile),
    no_cloudflare: draft.no_cloudflare,
    xfce: draft.xfce,
    xfce_port: draft.xfce_port,
    xfce_password: draft.xfce_password.trim() || null,
    profile: draft.profile || (selectedProfile !== "all" ? selectedProfile : null),
    sandbox_id: sandboxId,
    provider: draft.provider,
    model: draft.model,
    thought_level: draft.thought_level || null,
  };
}
