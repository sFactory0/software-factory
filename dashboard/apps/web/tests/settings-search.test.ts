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

  it("indexes Orchestration Spec sections and object fields, but not array items", () => {
    const extras = settingsIndexExtras({ hostItems: [], schemas: [t3Schema] });
    expect((extras.orchestration ?? []).map((entry) => entry.id)).toEqual([
      "settings-orchestration-schema-t3",
      "settings-orchestration-field-t3-default_mode",
      "settings-orchestration-field-t3-thread",
      "settings-orchestration-field-t3-thread-worktree",
      "settings-orchestration-field-t3-limits",
      "settings-orchestration-field-t3-limits-max_threads",
      "settings-orchestration-field-t3-tags",
    ]);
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

  it("opens the schema tab at the matching field", () => {
    const extras = settingsIndexExtras({ hostItems: [], schemas: [t3Schema] });
    expect(searchSettings("worktrees", extras).map((result) => result.href)).toEqual([
      "/settings?section=orchestration&schema=t3#settings-orchestration-field-t3-thread-worktree",
    ]);
  });

  it("leaves search unchanged when no runtime entries have loaded", () => {
    const none = settingsIndexExtras({ hostItems: [], schemas: [] });
    expect(filterSettingsSections("", none)).toHaveLength(SETTINGS_SECTIONS.length);
    expect(searchSettings("worktrees", none)).toEqual([]);
  });
});
