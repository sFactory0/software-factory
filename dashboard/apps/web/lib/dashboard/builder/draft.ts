import type { AppTemplateKind, ModelChoice, FallbackRequest } from "@dashboard/types";
import { LAUNCH_OPTIONS } from "@dashboard/types";

/** Everything the Builder form can say about the Builder Workspace to launch. */
export interface BuilderDraftState {
  prompt: string;
  name: string;
  repo: string | null;
  branch: string;
  template: AppTemplateKind;
  web_app: boolean;
  /** Start the thread by running the workspace's grill-with-docs skill on the prompt. */
  grill_with_docs: boolean;
  mobile_app: boolean;
  vm: boolean;
  memory: number | null;
  testing: boolean;
  full_clone: boolean;
  metro_port: number;
  modal: boolean;
  sops: boolean;
  react_native: boolean;
  no_cloudflare: boolean;
  xfce: boolean;
  xfce_port: number;
  xfce_password: string;
  profile: string;
  provider: string;
  model: string;
  thought_level: string;
  fallback: FallbackRequest;
}

export const DEFAULT_MODEL: ModelChoice = {
  provider: "antigravity",
  model: "gemini-4-hydrogen",
  label: "Antigravity · Gemini 4 Hydrogen",
  is_default: true,
  thought_levels: [
    { id: "low", label: "Low" },
    { id: "medium", label: "Medium" },
    { id: "high", label: "High" },
    { id: "xhigh", label: "Extra" },
  ],
  default_thought_level: "xhigh",
};

/** Builder UX defaults, layered over the CLI defaults the manifest serves. */
const BUILDER_LAUNCH_DEFAULTS: Record<string, boolean | number | string | null> = {
  vm: true,
  memory: 1,
  modal: true,
  sops: true,
  no_cloudflare: true,
  profile: "",
  xfce_password: "",
};

/** Every draft field that is a Launch Option, with the CLI default and the Builder's own overrides. */
function launchDefaults(): Record<string, unknown> {
  return {
    ...Object.fromEntries(LAUNCH_OPTIONS.map((option) => [option.name, option.default])),
    ...BUILDER_LAUNCH_DEFAULTS,
  };
}

export function initialDraft(): BuilderDraftState {
  return {
    ...(launchDefaults() as Pick<BuilderDraftState, keyof BuilderDraftState>),
    fallback: { mode: "default", sequence: [] },
    prompt: "",
    name: "",
    repo: null,
    branch: "",
    template: "nextjs",
    web_app: false,
    grill_with_docs: true,
    mobile_app: false,
    testing: false,
    provider: "antigravity",
    model: "gemini-4-hydrogen",
    thought_level: "xhigh",
  };
}

type Rule = (draft: BuilderDraftState) => BuilderDraftState;

/**
 * The rules that couple one field to another. Each takes the draft to the next draft, so the
 * Builder form never has to know which switches imply which.
 */
export const draftRules = {
  /** Back to new-app mode, with the web app unchecked as it starts. */
  clearRepository: (): Rule => (d) => ({ ...d, repo: null, branch: "", web_app: false }),

  /** An existing repository replaces new-app mode, so neither app flavour is scaffolded. */
  selectRepository:
    (repo: string, branch: string): Rule =>
    (d) => ({ ...d, repo, branch, mobile_app: false, web_app: false }),

  /** Picking a model resets thinking to that model's default (or none when it has no levels). */
  selectModel:
    (model: ModelChoice): Rule =>
    (d) => ({
      ...d,
      provider: model.provider,
      model: model.model,
      thought_level:
        model.thought_levels && model.thought_levels.length > 0 ? (model.default_thought_level ?? "") : "",
    }),

  /** The web app starts unchecked whatever the template; only a blank repo has no mobile flavour. */
  selectTemplate:
    (template: AppTemplateKind): Rule =>
    (d) =>
      template === "nextjs"
        ? { ...d, template, web_app: false }
        : { ...d, template, mobile_app: false, web_app: false },

  /** Turning the VM off drops its memory; turning it on restores at least 1 GB. */
  setVm:
    (on: boolean): Rule =>
    (d) => ({ ...d, vm: on, memory: on ? (d.memory ?? 1) : null }),

  /** The XFCE desktop needs a VM. */
  setXfce:
    (on: boolean): Rule =>
    (d) => ({
      ...d,
      xfce: on,
      vm: on ? true : d.vm,
      memory: on ? (d.memory ?? 1) : d.memory,
    }),
};
