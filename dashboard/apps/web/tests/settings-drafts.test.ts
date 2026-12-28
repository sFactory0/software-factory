import { describe, expect, it } from "vitest";
import { draftSectionDirty } from "@/components/settings/settings-drafts";

const base = {
  settings: {
    writing_model: "codex-luna",
    writing_effort: "low",
    default_repository: "sFactory0/software-factory",
    issue_improvement_prompt: "Prompt",
  },
  specWritingModel: null,
  specWritingEffort: null,
  specPrompts: null,
  general: {},
  prompts: {},
  orchestrationDirtySections: {},
  orchestrationYamlDirty: false,
};

describe("settings draft dirty flags", () => {
  it("attributes the General catalog draft to General and keeps Orchestration to T3 and Raw YAML", () => {
    const catalogDraft = draftSectionDirty({
      ...base,
      orchestrationDirtySections: { models: true },
    });
    expect(catalogDraft.general).toBe(true);
    expect(catalogDraft.orchestration).toBe(false);

    expect(draftSectionDirty({
      ...base,
      orchestrationDirtySections: { writing_model: true, prompts: true, opencode: true },
    }).orchestration).toBe(false);
    expect(draftSectionDirty({
      ...base,
      orchestrationDirtySections: { t3: true },
    }).orchestration).toBe(true);
    expect(draftSectionDirty({ ...base, orchestrationYamlDirty: true }).orchestration).toBe(true);
  });

  it("reports OpenCode draft dirty separately from General and Orchestration", () => {
    const flags = draftSectionDirty({
      ...base,
      orchestrationDirtySections: { opencode: true },
    });
    expect(flags).toEqual({ general: false, prompts: false, orchestration: false, opencode: true });
  });

  it("keeps selection, Default Repository, and Prompt dirty behavior", () => {
    expect(draftSectionDirty({ ...base, general: { writingModel: "antigravity-helium" } }).general).toBe(true);
    expect(draftSectionDirty({ ...base, general: { defaultRepo: "" } }).general).toBe(true);
    expect(draftSectionDirty({ ...base, prompts: { issueImprovement: "Edit" } }).prompts).toBe(true);
    expect(draftSectionDirty({ ...base, prompts: { issueImprovement: "Prompt" } }).prompts).toBe(false);
  });
});
