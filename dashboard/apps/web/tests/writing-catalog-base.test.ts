import { afterEach, describe, expect, it, vi } from "vitest";
import {
  mergeOrchestrationServer,
  mergeOrchestrationYamlServer,
  standaloneOrchestrationFromServer,
  type OrchestrationDraftState,
} from "@/components/settings/settings-drafts";
import { saveAgentConfigSections, saveAgentConfigYaml, validateAgentConfigYaml } from "@/lib/agent-config";

type Doc = Record<string, Record<string, unknown>>;

const catalog = (ids: string[]) => ids.map((id) => ({ id, provider: "codex", model: `${id}-model`, label: id }));

// The server's spec before and after a deploy that adds the built-in entry "codex-next".
const BEFORE: Doc = {
  models: { builder: [], writing: catalog(["antigravity-helium", "codex-luna"]) },
  prompts: { issue_improvement_prompt: "Prompt" },
};
const AFTER: Doc = {
  models: { builder: [], writing: catalog(["antigravity-helium", "codex-luna", "codex-next"]) },
  prompts: { issue_improvement_prompt: "Prompt" },
};
const EDITED_MODELS = { builder: [], writing: catalog(["antigravity-helium"]) };

function loaded(base: string): OrchestrationDraftState {
  return { draft: structuredClone(BEFORE), baseline: structuredClone(BEFORE), writingBase: base };
}

afterEach(() => {
  vi.unstubAllGlobals();
});

describe("Orchestration drafts keep the built-in catalog base they were made against", () => {
  it("a clean models draft follows the server and takes its new base", () => {
    const next = mergeOrchestrationServer(loaded("H0"), AFTER, [], "H1");

    expect(next.writingBase).toBe("H1");
    expect(next.draft?.models).toEqual(AFTER.models);
  });

  it("a dirty models draft keeps the base it was edited against, so a later save is checked against it", () => {
    const dirty: OrchestrationDraftState = { ...loaded("H0"), draft: { ...structuredClone(BEFORE), models: EDITED_MODELS } };

    const next = mergeOrchestrationServer(dirty, AFTER, [], "H1");

    expect(next.writingBase).toBe("H0");
    expect(next.draft?.models).toEqual(EDITED_MODELS);
    expect(next.baseline).toEqual(AFTER);
  });

  it("saving the models section replaces the draft and takes the new base", () => {
    const dirty: OrchestrationDraftState = { ...loaded("H0"), draft: { ...structuredClone(BEFORE), models: EDITED_MODELS } };

    const next = mergeOrchestrationServer(dirty, AFTER, ["models"], "H1");

    expect(next.writingBase).toBe("H1");
    expect(next.draft?.models).toEqual(AFTER.models);
  });

  it("a dirty prompts draft leaves the models base alone", () => {
    const dirty: OrchestrationDraftState = {
      ...loaded("H0"),
      draft: { ...structuredClone(BEFORE), prompts: { issue_improvement_prompt: "Edited" } },
    };

    const next = mergeOrchestrationServer(dirty, AFTER, [], "H1");

    expect(next.writingBase).toBe("H1");
  });

  it("with no draft yet, the server's base is taken", () => {
    const next = mergeOrchestrationServer({ draft: null, baseline: null, writingBase: null }, AFTER, [], "H1");

    expect(next.writingBase).toBe("H1");
    expect(next.draft).toEqual(AFTER);
  });
});

describe("The raw YAML draft keeps the base its text was read with (ADR 0235 decision 2)", () => {
  it("a clean raw draft follows the server's text and takes the base it was read with", () => {
    const next = mergeOrchestrationYamlServer({ draft: "stored", baseline: "stored", writingBase: "H0" }, "stored-new", "H1");

    expect(next).toEqual({ draft: "stored-new", baseline: "stored-new", writingBase: "H1" });
  });

  it("a dirty raw draft keeps its text and its own base while the models base follows the server", () => {
    // The clean models draft moves to H1 under a server sync; the dirty raw text must still be checked against H0.
    const models = mergeOrchestrationServer(loaded("H0"), AFTER, [], "H1");
    const raw = mergeOrchestrationYamlServer({ draft: "edited", baseline: "stored", writingBase: "H0" }, "stored-new", "H1");

    expect(models.writingBase).toBe("H1");
    expect(raw).toEqual({ draft: "edited", baseline: "stored-new", writingBase: "H0" });
  });

  it("a forced raw sync after a save takes the server's text and base even when the draft was dirty", () => {
    const next = mergeOrchestrationYamlServer({ draft: "edited", baseline: "stored", writingBase: "H0" }, "saved", "H1", true);

    expect(next).toEqual({ draft: "saved", baseline: "saved", writingBase: "H1" });
  });
});

describe("Orchestration saves send the built-in catalog base", () => {
  function capture(): { calls: { url: string; body: Record<string, unknown> }[] } {
    const calls: { url: string; body: Record<string, unknown> }[] = [];
    vi.stubGlobal("fetch", vi.fn(async (url: string, init?: RequestInit) => {
      calls.push({ url, body: JSON.parse(String(init?.body)) as Record<string, unknown> });
      return Response.json({ sections: {}, document: {}, default_document: {} });
    }));
    return { calls };
  }

  it("a whole-catalog section save sends the base it was edited against", async () => {
    const { calls } = capture();

    await saveAgentConfigSections({ models: EDITED_MODELS }, false, "H0");

    expect(calls[0]?.body.base_writing_hash).toBe("H0");
    expect(calls[0]?.body.sections).toEqual({ models: EDITED_MODELS });
  });

  it("a partial section save that names no catalog sends no base", async () => {
    const { calls } = capture();

    await saveAgentConfigSections({ prompts: { issue_improvement_prompt: "Prompt" } });

    expect(calls[0]?.body).not.toHaveProperty("base_writing_hash");
  });

  it("a raw YAML save sends the base it was edited against", async () => {
    const { calls } = capture();

    await saveAgentConfigYaml("models: {}", "H0");

    expect(calls[0]?.body.base_writing_hash).toBe("H0");
    expect(calls[0]?.body.yaml).toBe("models: {}");
  });

  it("a raw YAML validation sends the base it was edited against, as a save does", async () => {
    const { calls } = capture();

    await validateAgentConfigYaml("models: {}", "H0");

    expect(calls[0]?.url).toBe("/api/agent-config/validate");
    expect(calls[0]?.body.base_writing_hash).toBe("H0");
    expect(calls[0]?.body.yaml).toBe("models: {}");
  });
});

describe("A standalone reload replaces the document and its catalog base together (ADR 0235 decision 2)", () => {
  it("a second load takes the second response's document and base, not the first load's", () => {
    const firstLoad = standaloneOrchestrationFromServer(BEFORE, "H0");
    const secondLoad = standaloneOrchestrationFromServer(AFTER, "H1");

    expect(firstLoad.writingBase).toBe("H0");
    expect(secondLoad).toEqual({ document: AFTER, writingBase: "H1" });
  });
});
