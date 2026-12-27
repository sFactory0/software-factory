import { createElement } from "react";
import { renderToStaticMarkup } from "react-dom/server";
import { describe, expect, it } from "vitest";
import type { HostConfigItem } from "@dashboard/types";
import type { SectionSchema } from "@/lib/agent-config";
import { SchemaField } from "@/components/settings/orchestration-schema-field";
import {
  SETTINGS_SECTIONS,
  filterSettingsSections,
  searchSettings,
  settingsSectionEntries,
  settingsSectionMeta,
} from "@/components/settings/sections";
import {
  isEditableElement,
  isSearchShortcut,
  searchKeyOutcome,
  settingsIndexExtras,
} from "@/components/settings/settings-search";

const hostItem = (over: Partial<HostConfigItem> & Pick<HostConfigItem, "key" | "label" | "type">): HostConfigItem => ({
  secret: false,
  exportable: true,
  section: "general",
  configured: true,
  source: "default",
  updated_at: null,
  value: null,
  sandbox_type: null,
  options: [],
  ...over,
});

const hostItems = [
  hostItem({ key: "git_name", label: "Git name (runtime)", type: "text", value: "Ada", source: "saved" }),
  // Connection keys are not Host Defaults, even though they arrive in the same list.
  hostItem({ key: "tunnel_domain", label: "Tunnel domain", type: "domain" }),
  hostItem({
    key: "modal_gvisor_cpu_limit",
    label: "Modal gVisor CPU limit",
    type: "cpu-count",
    sandbox_type: "modal-gvisor",
    value: "8",
  }),
];

const t3Schema: SectionSchema = {
  name: "t3",
  title: "T3",
  description: "T3 thread defaults.",
  schema: {
    type: "object",
    properties: {
      default_mode: { type: "string", title: "Default mode", description: "How new threads start." },
      thread: { type: "object", properties: { worktree: { type: "boolean", title: "Use worktrees" } } },
      limits: {
        anyOf: [{ type: "null" }, { type: "object", properties: { max_threads: { type: "integer", title: "Max threads" } } }],
      },
      tags: { type: "array", items: { type: "string" } },
    },
  },
};

const opencodeSchema: SectionSchema = {
  name: "opencode",
  title: "OpenCode",
  description: "Non-secret OpenCode settings.",
  schema: {
    type: "object",
    properties: {
      settings: {
        type: "object",
        title: "OpenCode deep settings map",
        description: "OpenCode deep settings map entries.",
        additionalProperties: true,
      },
    },
  },
};

const modelsSchema: SectionSchema = {
  name: "models",
  title: "Models",
  description: "Model catalogs.",
  schema: {
    type: "object",
    properties: {
      writing: {
        type: "array",
        title: "Writing catalog rows",
        items: {
          type: "object",
          properties: { id: { type: "string", title: "Catalog entry identifier" } },
        },
      },
    },
  },
};

const writingModelSchema: SectionSchema = {
  name: "writing_model",
  title: "Writing Model",
  description: "Writing Model selection.",
  schema: {
    type: "object",
    properties: {
      selected: { type: "string", title: "Selected writing model" },
      effort: { anyOf: [{ type: "string" }, { type: "null" }], title: "Writing model effort" },
    },
  },
};

const promptsSchema: SectionSchema = {
  name: "prompts",
  title: "Prompts",
  description: "Prompt spec.",
  schema: {
    type: "object",
    properties: {
      issue_improvement_prompt: { type: "string", title: "Improvement prompt body" },
    },
  },
};

describe("keyboard handling in the settings search field", () => {
  it.each([
    ["ArrowDown", 0, 3, { type: "move", index: 1 }],
    ["ArrowDown", 2, 3, { type: "move", index: 0 }],
    ["ArrowUp", 0, 3, { type: "move", index: 2 }],
    ["ArrowUp", 1, 3, { type: "move", index: 0 }],
    ["Enter", 1, 3, { type: "jump", index: 1 }],
    ["Enter", 0, 0, null],
    ["ArrowDown", 0, 0, null],
    ["Escape", 0, 0, { type: "clear" }],
    ["Escape", 2, 5, { type: "clear" }],
    ["a", 0, 3, null],
  ])("%s with the result at index %i of %i", (key, index, count, expected) => {
    expect(searchKeyOutcome(key, index, count)).toEqual(expected);
  });
});

describe("settings search shortcuts", () => {
  const press = (key: string, modifiers: { metaKey?: boolean; ctrlKey?: boolean; altKey?: boolean } = {}) => ({
    key,
    metaKey: false,
    ctrlKey: false,
    altKey: false,
    ...modifiers,
  });

  it.each([
    ["/ opens the search", press("/"), true],
    ["/ with Ctrl stays with the browser", press("/", { ctrlKey: true }), false],
    ["/ with Alt is not a shortcut", press("/", { altKey: true }), false],
    ["Cmd+K opens the search", press("k", { metaKey: true }), true],
    ["Ctrl+K opens the search", press("K", { ctrlKey: true }), true],
    ["K alone is typing", press("k"), false],
    ["Ctrl+Alt+K is not a shortcut", press("k", { ctrlKey: true, altKey: true }), false],
  ])("%s", (_label, event, expected) => {
    expect(isSearchShortcut(event)).toBe(expected);
  });

  it.each([
    [{ tagName: "INPUT" }, true],
    [{ tagName: "textarea" }, true],
    [{ tagName: "SELECT" }, true],
    [{ tagName: "DIV", isContentEditable: true }, true],
    [{ tagName: "BUTTON" }, false],
    [null, false],
  ])("treats %j as a text field: %s", (element, expected) => {
    expect(isEditableElement(element)).toBe(expected);
  });
});

describe("runtime search index", () => {
  it("adds loaded Host Defaults rows, and a sandbox resource opens its sandbox type", () => {
    const extras = settingsIndexExtras({ hostItems, schemas: [] });
    expect((extras["host-defaults"] ?? []).map((entry) => entry.id)).toEqual([
      "settings-host-git_name",
      "settings-host-modal_gvisor_cpu_limit",
    ]);
    expect(searchSettings("cpu limit", extras).map((result) => result.href)).toContain(
      "/settings?section=host-defaults&sandbox=modal-gvisor#settings-host-modal_gvisor_cpu_limit",
    );
  });

  it("keeps the static label when a runtime entry declares the same id", () => {
    const extras = settingsIndexExtras({ hostItems, schemas: [] });
    const gitName = settingsSectionEntries(settingsSectionMeta("host-defaults"), extras).filter(
      (entry) => entry.id === "settings-host-git_name",
    );
    expect(gitName.map((entry) => entry.label)).toEqual(["Git name"]);
  });

  it("indexes T3 schema fields under Orchestration with their rendered IDs and no schema tab", () => {
    const extras = settingsIndexExtras({ hostItems: [], schemas: [t3Schema] });
    expect((extras.orchestration ?? []).map((entry) => entry.id)).toEqual([
      "settings-orchestration-field-t3-default_mode",
      "settings-orchestration-field-t3-thread",
      "settings-orchestration-field-t3-thread-worktree",
      "settings-orchestration-field-t3-limits",
      "settings-orchestration-field-t3-limits-max_threads",
      "settings-orchestration-field-t3-tags",
    ]);
    expect((extras.orchestration ?? []).every((entry) => entry.params === undefined)).toBe(true);
  });

  it("groups moved schema fields under their owning sections and points them at real anchors", () => {
    const extras = settingsIndexExtras({
      hostItems: [],
      schemas: [t3Schema, modelsSchema, writingModelSchema, promptsSchema, opencodeSchema],
    });
    expect((extras.orchestration ?? []).every((entry) => entry.id.startsWith("settings-orchestration-field-t3-"))).toBe(true);
    expect(extras.general).toEqual(expect.arrayContaining([
      expect.objectContaining({
        id: "settings-orchestration-field-models-writing",
        label: "Writing catalog rows",
        targetId: "settings-writing-catalog",
      }),
      expect.objectContaining({
        id: "settings-orchestration-field-writing_model-selected",
        targetId: "settings-writing-model",
      }),
      expect.objectContaining({
        id: "settings-orchestration-field-writing_model-effort",
        targetId: "settings-writing-model",
      }),
    ]));
    expect(extras.prompts).toEqual([
      expect.objectContaining({
        id: "settings-orchestration-field-prompts-issue_improvement_prompt",
        targetId: "settings-issue-improvement",
      }),
    ]);
    expect(extras.opencode).toEqual([
      expect.objectContaining({
        id: "settings-orchestration-field-opencode-settings",
        label: "OpenCode deep settings map",
      }),
    ]);
    expect(extras.opencode?.[0]?.targetId).toBeUndefined();
    expect(extras.opencode?.[0]?.params).toBeUndefined();

    expect(searchSettings("writing catalog rows", extras).map((result) => result.href)).toContain(
      "/settings?section=general#settings-writing-catalog",
    );
    expect(searchSettings("selected writing model", extras).map((result) => result.href)).toContain(
      "/settings?section=general#settings-writing-model",
    );
    expect(searchSettings("improvement prompt body", extras).map((result) => result.href)).toContain(
      "/settings?section=prompts#settings-issue-improvement",
    );
    expect(searchSettings("opencode deep settings map", extras).map((result) => result.href)).toContain(
      "/settings?section=opencode#settings-orchestration-field-opencode-settings",
    );
  });

  it("renders the OpenCode field ID the runtime index points to", () => {
    const extras = settingsIndexExtras({ hostItems: [], schemas: [opencodeSchema] });
    const indexed = (extras.opencode ?? []).map((entry) => entry.id);
    expect(indexed).toEqual(["settings-orchestration-field-opencode-settings"]);
    const html = renderToStaticMarkup(
      createElement(SchemaField, {
        name: "opencode",
        schema: opencodeSchema.schema,
        value: { settings: { formatter: false } },
        path: ["opencode"],
        isRoot: true,
        onChange: () => {},
      }),
    );
    for (const id of indexed) expect(html).toContain(`id="${id}"`);
  });

  it("gives each indexed field the element id the schema form renders", () => {
    const indexed = (settingsIndexExtras({ hostItems: [], schemas: [t3Schema] }).orchestration ?? [])
      .map((entry) => entry.id)
      .filter((id) => id.startsWith("settings-orchestration-field-"));
    const html = renderToStaticMarkup(
      createElement(SchemaField, {
        name: "t3",
        schema: t3Schema.schema,
        value: { default_mode: "new", thread: { worktree: true }, limits: { max_threads: 4 }, tags: [] },
        path: ["t3"],
        isRoot: true,
        onChange: () => {},
      }),
    );
    expect(indexed).toHaveLength(6);
    for (const id of indexed) {
      expect(html).toContain(`id="${id}"`);
    }
  });

  it("opens the T3 field in Orchestration without a schema parameter", () => {
    const extras = settingsIndexExtras({ hostItems: [], schemas: [t3Schema] });
    expect(searchSettings("worktrees", extras).map((result) => result.href)).toEqual([
      "/settings?section=orchestration#settings-orchestration-field-t3-thread-worktree",
    ]);
  });

  it("leaves search unchanged when no runtime entries have loaded", () => {
    const none = settingsIndexExtras({ hostItems: [], schemas: [] });
    expect(filterSettingsSections("", none)).toHaveLength(SETTINGS_SECTIONS.length);
    expect(searchSettings("worktrees", none)).toEqual([]);
  });
});
