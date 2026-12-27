import { createElement } from "react";
import { renderToStaticMarkup } from "react-dom/server";
import { afterEach, describe, expect, it, vi } from "vitest";
import { SchemaField } from "@/components/settings/orchestration-schema-field";
import { ApplyResultsList, DriftNotice, RawYamlEditor } from "@/components/settings/settings-controls";
import { diffLines as diff } from "@/lib/text-diff";
import {
  AgentConfigSaveError,
  buildGeneralAgentConfigWrite,
  canonicalEqual,
  isStaleWritingCatalogError,
  nextEffortForModel,
  saveAgentConfigSections,
  saveGeneralAgentConfig,
  savePromptsViaSpec,
  saveWritingModelViaSpec,
  scaffoldSchemaValue,
} from "@/lib/agent-config";

afterEach(() => {
  vi.unstubAllGlobals();
});

describe("Orchestration Spec controls", () => {
  it("renders nested controls from a schema with referenced definitions", () => {
    const html = renderToStaticMarkup(createElement(SchemaField, {
      name: "entries",
      schema: { type: "object", additionalProperties: { $ref: "#/$defs/Entry" } },
      definitions: {
        Entry: { type: "object", properties: { target: { $ref: "#/$defs/Target" } } },
        Target: { type: "object", properties: { provider: { type: "string" }, model: { type: "string" }, effort: { type: "string" } } },
      },
      value: { lookup: { target: { provider: "codex", model: "gpt-6-luna", effort: "medium" } } },
      path: ["catalog", "entries"],
      onChange: vi.fn(),
    }));

    expect(html).toContain("lookup");
    expect(html).toContain("Provider");
    expect(html).toContain("gpt-6-luna");
    expect(html).toContain("medium");
    expect(html).toContain("Add entry");
  });

  it("handles nullable arrays, open additionalProperties maps, string/boolean options, and multiline prompts", () => {
    const html = renderToStaticMarkup(createElement(SchemaField, {
      name: "root",
      isRoot: true,
      schema: {
        type: "object",
        properties: {
          options: { anyOf: [{ type: "array", items: { type: "string" } }, { type: "null" }] },
          settings: { type: "object", additionalProperties: true },
          choice_options: {
            type: "object",
            additionalProperties: { anyOf: [{ type: "string" }, { type: "boolean" }] },
          },
          issue_improvement_prompt: { type: "string", minLength: 1, maxLength: 20000 },
          effort_mode: { anyOf: [{ type: "string" }, { const: "off", type: "string" }] },
        },
      },
      value: {
        options: ["a", "b"],
        settings: { mcp: { local: true } },
        choice_options: { fast: true, effort: "xhigh" },
        issue_improvement_prompt: "Line 1\nLine 2",
        effort_mode: "claude-haiku-5-5",
      },
      path: ["test"],
      onChange: vi.fn(),
    }));

    expect(html).toContain("Move up");
    expect(html).toContain("Move down");
    expect(html).toContain("mcp (JSON)");
    expect(html).toContain("Add entry");
    expect(html).not.toContain("Add role");
    expect(html).toContain("<textarea");
    expect(html).toContain("Line 1\nLine 2");
    expect(html).toContain("claude-haiku-5-5");
  });

  it("renders the optional T3 Auto-settle block from its referenced schema", () => {
    const html = renderToStaticMarkup(createElement(SchemaField, {
      name: "t3",
      isRoot: true,
      schema: {
        type: "object",
        properties: {
          auto_settle: {
            anyOf: [{ $ref: "#/$defs/T3AutoSettle" }, { type: "null" }],
            default: null,
          },
        },
      },
      definitions: {
        T3AutoSettle: {
          type: "object",
          properties: {
            inactive_days: { anyOf: [{ type: "integer" }, { type: "null" }] },
            on_merge: { type: "boolean" },
            keep_pull_requests: { type: "boolean" },
          },
        },
      },
      value: { auto_settle: { inactive_days: 14, on_merge: true, keep_pull_requests: false } },
      path: ["t3"],
      onChange: vi.fn(),
    }));

    expect(html).toContain("Auto settle");
    expect(html).toContain("Inactive days");
    expect(html).toContain("On merge");
    expect(html).toContain("Keep pull requests");
    expect(html).toContain('value="14"');
  });

  it("scaffolds nested required object values cleanly from schema", () => {
    const skeleton = scaffoldSchemaValue(
      {
        $ref: "#/$defs/Role",
      },
      {
        Role: {
          type: "object",
          properties: {
            delegate: { $ref: "#/$defs/Delegate" },
            native: { anyOf: [{ type: "object" }, { type: "null" }], default: null },
            fallback: { type: "array", items: { $ref: "#/$defs/Delegate" } },
          },
        },
        Delegate: {
          type: "object",
          properties: {
            provider: { type: "string" },
            model: { type: "string" },
            effort: { type: "string" },
          },
        },
      },
    );
    expect(skeleton).toEqual({
      delegate: { provider: "", model: "", effort: "" },
      native: null,
      fallback: [],
    });
    expect(canonicalEqual({ b: 2, a: 1 }, { a: 1, b: 2 })).toBe(true);
  });

  it("shows an accurate ordered diff and keep/reset choices for a drifted Customized Section", () => {
    const html = renderToStaticMarkup(createElement(DriftNotice, {
      savedYaml: "prompts:\n  shared: true\n  value: old",
      defaultYaml: "prompts:\n  shared: true\n  value: new\n  added: true",
      onKeep: vi.fn(),
      onReset: vi.fn(),
    }));
    expect(html).toContain("Built-in Default changed");
    expect(html).toContain("Keep current copy");
    expect(html).toContain("Reset to default");
    expect(html).toContain("-   value: old");
    expect(html).toContain("+   value: new");
    expect(html).toContain("+   added: true");
    expect(diff("same", "same")).toContain("--- saved/default");
    // Repeated YAML lines in separate positions stay visible when changed.
    const repeated = diff("a:\n  model: x\nb:\n  model: x", "a:\n  model: x\nb:\n  model: y");
    expect(repeated).toContain("-   model: x");
    expect(repeated).toContain("+   model: y");
  });

  it("renders the raw YAML editor, validation path, file controls, and both comparisons", () => {
    const html = renderToStaticMarkup(createElement(RawYamlEditor, {
      raw: "t3: {}",
      storedYaml: "t3:\n  driver_order: []",
      defaultYaml: "t3:\n  default_thread_env_mode: worktree",
      validation: { valid: false, errors: [{ section: "t3", path: "t3.driver_order", message: "Field required" }] },
      saving: false,
      onChange: vi.fn(),
      onValidate: vi.fn(),
      onSave: vi.fn(),
    }));
    expect(html).toContain('aria-label="Orchestration Spec YAML"');
    expect(html).toContain("Validate YAML");
    expect(html).toContain("Save YAML");
    expect(html).toContain("Download");
    expect(html).toContain("Upload");
    expect(html).toContain("Workspace → General");
    expect(html).not.toContain("Models table");
    expect(html).toContain("<strong>t3</strong> · t3.driver_order: Field required");
    expect(html).toContain("Diff against stored spec");
    expect(html).toContain("Diff against Built-in Default");
  });

  it("renders every Apply effect bucket for each sandbox", () => {
    const html = renderToStaticMarkup(createElement(ApplyResultsList, { results: [{
      sandbox: { id: "sbx-1", name: "builder" }, ok: true, applied: ["writing_model"],
      needs_new_session: ["/etc/codex/config.toml"], needs_relaunch: ["opencode"], needs_new_sandbox: ["t3"],
      message: "Live patch applied.",
    }] }));
    expect(html).toContain("builder");
    expect(html).toContain("Applied:");
    expect(html).toContain("writing_model");
    expect(html).toContain("Needs new session:");
    expect(html).toContain("/etc/codex/config.toml");
    expect(html).toContain("Needs relaunch:");
    expect(html).toContain("opencode");
    expect(html).toContain("Needs new sandbox:");
    expect(html).toContain("t3");
  });

  it("moves Writing Model and Prompts saves onto /api/agent-config and refreshes Factory Settings", async () => {
    const fetchMock = vi.fn(async (_url: string, init?: RequestInit) => {
      const payload = JSON.parse(String(init?.body)) as { sections: Record<string, Record<string, string>> };
      return Response.json({
        yaml: "yaml",
        sections: {},
        document: payload.sections,
        default_yaml: "yaml",
        default_document: payload.sections,
        section_yaml: {},
        default_section_yaml: {},
      });
    });
    vi.stubGlobal("fetch", fetchMock);
    const reloadSettings = vi.fn(async () => undefined);
    const notify = vi.fn();

    await saveWritingModelViaSpec({
      writingModel: "codex-bad",
      options: [{
        id: "codex-bad", provider: "codex", model: "gpt-6-luna", label: "Codex Luna",
        is_default: false, thought_levels: [], issues_ready: false, issues_detail: "signed out",
      }],
      reloadSettings,
      notify,
    });
    expect(fetchMock.mock.calls[0]?.[0]).toBe("/api/agent-config");
    expect(JSON.parse(String(fetchMock.mock.calls[0]?.[1]?.body))).toEqual({
      sections: { writing_model: { selected: "codex-bad" } },
      replace: false,
    });
    expect(reloadSettings).toHaveBeenCalledTimes(1);
    expect(notify).toHaveBeenCalledWith(
      "Saved. Scratchpad Issues cannot use Codex Luna yet: signed out",
      "info",
    );

    await savePromptsViaSpec({
      issueImprovementPrompt: "Improve prompt",
      reloadSettings,
      notify,
    });
    expect(fetchMock.mock.calls[1]?.[0]).toBe("/api/agent-config");
    expect(JSON.parse(String(fetchMock.mock.calls[1]?.[1]?.body))).toEqual({
      sections: { prompts: { issue_improvement_prompt: "Improve prompt" } },
      replace: false,
    });
    expect(reloadSettings).toHaveBeenCalledTimes(2);
    expect(notify).toHaveBeenCalledWith("Prompts saved.", "success");
  });

  it("builds one combined General request and omits writing_model when only the catalog changed", () => {
    const writingCatalog = [{ id: "codex-luna", provider: "codex", model: "gpt-6-luna", label: "Codex · Luna" }];
    const builderCatalog = [{ provider: "codex", model: "gpt-5.4", label: "Codex · Default" }];
    expect(buildGeneralAgentConfigWrite({
      writingModelChanged: true,
      catalogChanged: true,
      writingModel: "codex-luna",
      writingEffort: "high",
      writingCatalog,
      builderCatalog,
      writingBaseHash: "H0",
    })).toEqual({
      sections: {
        models: { builder: builderCatalog, writing: writingCatalog },
        writing_model: { selected: "codex-luna", effort: "high" },
      },
      baseWritingHash: "H0",
    });
    expect(buildGeneralAgentConfigWrite({
      writingModelChanged: false,
      catalogChanged: true,
      writingModel: "codex-luna",
      writingEffort: "high",
      writingCatalog,
      builderCatalog,
      writingBaseHash: "H0",
    })).toEqual({
      sections: { models: { builder: builderCatalog, writing: writingCatalog } },
      baseWritingHash: "H0",
    });
    expect(buildGeneralAgentConfigWrite({
      writingModelChanged: true,
      catalogChanged: false,
      writingModel: "codex-luna",
      writingEffort: "low",
      writingBaseHash: "H0",
    })).toEqual({
      sections: { writing_model: { selected: "codex-luna", effort: "low" } },
      baseWritingHash: undefined,
    });
  });

  it("saves General changes in one PUT /api/agent-config and refreshes Factory Settings", async () => {
    const calls: { url: string; body: Record<string, unknown> }[] = [];
    const fetchMock = vi.fn(async (url: string, init?: RequestInit) => {
      calls.push({ url, body: JSON.parse(String(init?.body)) as Record<string, unknown> });
      return Response.json({
        yaml: "yaml",
        sections: {},
        document: { writing_model: { selected: "codex-luna", effort: "high" } },
        default_document: { writing_model: { selected: "codex-luna" } },
        default_yaml: "yaml",
        section_yaml: {},
        default_section_yaml: {},
      });
    });
    vi.stubGlobal("fetch", fetchMock);
    const reloadSettings = vi.fn(async () => undefined);
    const notify = vi.fn();
    const catalog = [{ id: "codex-luna", provider: "codex", model: "gpt-6-luna", label: "Codex · Luna" }];
    const result = await saveGeneralAgentConfig({
      writingModelChanged: false,
      catalogChanged: true,
      writingModel: "codex-luna",
      writingCatalog: catalog,
      builderCatalog: [{ provider: "codex", model: "gpt-5.4", label: "Codex · Default" }],
      writingBaseHash: "H0",
      options: [{
        id: "codex-luna", provider: "codex", model: "gpt-6-luna", label: "Codex · Luna",
        is_default: false, thought_levels: [], issues_ready: true, issues_detail: "ready",
      }],
      reloadSettings,
      notify,
    });

    expect(calls).toHaveLength(1);
    expect(calls[0]?.url).toBe("/api/agent-config");
    expect(calls[0]?.body).toEqual({
      sections: {
        models: {
          builder: [{ provider: "codex", model: "gpt-5.4", label: "Codex · Default" }],
          writing: catalog,
        },
      },
      replace: false,
      base_writing_hash: "H0",
    });
    expect(result.writtenSections).toEqual(["models"]);
    expect(reloadSettings).toHaveBeenCalledTimes(1);
    expect(notify).toHaveBeenCalledWith("Writing Model catalog saved.", "success");
  });

  it("keeps stale or missing catalog base refusals identifiable by HTTP status", async () => {
    vi.stubGlobal("fetch", vi.fn(async () => Response.json({ detail: "catalog changed" }, { status: 409 })));
    let caught: unknown;
    try {
      await saveAgentConfigSections({ models: { builder: [], writing: [] } }, false, "old");
    } catch (reason) {
      caught = reason;
    }
    expect(caught).toBeInstanceOf(AgentConfigSaveError);
    expect((caught as AgentConfigSaveError).status).toBe(409);
    expect(isStaleWritingCatalogError(caught)).toBe(true);
    expect(isStaleWritingCatalogError(new AgentConfigSaveError("missing base", null, 428))).toBe(true);
    expect(isStaleWritingCatalogError(new AgentConfigSaveError("validation", null, 400))).toBe(false);
    expect(isStaleWritingCatalogError(new Error("other"))).toBe(false);
  });

  it("updates Thinking Effort when the selected model changes", () => {
    const luna = {
      id: "codex-luna", provider: "codex", model: "gpt-6-luna", label: "Codex · GPT-6 Luna",
      is_default: false, default_thought_level: "medium",
      thought_levels: [
        { id: "low", label: "Low" }, { id: "medium", label: "Medium" },
        { id: "high", label: "High" }, { id: "xhigh", label: "Extra High" }, { id: "max", label: "Max" },
      ],
      issues_ready: true, issues_detail: "ready",
    };
    const deepseek = {
      id: "opencode-go-deepseek", provider: "opencode", model: "opencode-go/deepseek-v4.1-flash",
      label: "OpenCode Go · DeepSeek V4.1 Flash 1214", is_default: false, default_thought_level: "high",
      thought_levels: [{ id: "low", label: "Low" }, { id: "high", label: "High" }, { id: "max", label: "Max" }],
      issues_ready: true, issues_detail: "ready",
    };

    // Incompatible effort resets to the new model's declared default; compatible effort is preserved.
    expect(nextEffortForModel(deepseek, "medium")).toBe("high");
    expect(nextEffortForModel(deepseek, "low")).toBe("low");
    expect(nextEffortForModel(luna, "ultrathink")).toBe("medium");
  });
});
