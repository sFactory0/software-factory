import { createElement } from "react";
import { renderToStaticMarkup } from "react-dom/server";
import { describe, expect, it, vi } from "vitest";
import { OpenCodeSettingsPanel } from "@/components/settings/opencode-section";
import type { AgentConfigResponse, SectionSchema } from "@/lib/agent-config";

const schema: SectionSchema = {
  name: "opencode",
  title: "OpenCode",
  description: "Non-secret OpenCode MCP and formatter settings.",
  schema: {
    type: "object",
    properties: {
      settings: {
        type: "object",
        title: "Settings",
        description: "Non-secret OpenCode MCP and formatter settings.",
        additionalProperties: true,
      },
    },
  },
};

const baseConfig: AgentConfigResponse = {
  yaml: "opencode:\n  settings:\n    formatter: false\n",
  default_yaml: "opencode:\n  settings:\n    formatter: false\n",
  sections: { opencode: { state: "following", default_changed: false } },
  document: {},
  default_document: {},
  section_yaml: { opencode: "opencode:\n  settings:\n    formatter: false\n" },
  default_section_yaml: { opencode: "opencode:\n  settings:\n    formatter: false\n" },
};

const document = {
  opencode: {
    settings: {
      formatter: false,
      mcp: { context7: { type: "remote" } },
    },
  },
};

const actions = {
  onChange: vi.fn(),
  onSave: vi.fn(),
  onReset: vi.fn(),
  onKeep: vi.fn(),
};

function render(patch: Partial<Parameters<typeof OpenCodeSettingsPanel>[0]> = {}) {
  return renderToStaticMarkup(
    createElement(OpenCodeSettingsPanel, {
      schema,
      config: baseConfig,
      document,
      saving: false,
      sectionDirty: false,
      canReset: false,
      drift: false,
      ...actions,
      ...patch,
    }),
  );
}

describe("Workspace → OpenCode settings panel", () => {
  it("renders structured opencode.settings controls with following state and disabled actions", () => {
    const html = render();

    expect(html).toContain("OpenCode settings");
    expect(html).toContain("Following default");
    expect(html).toContain('id="settings-orchestration-field-opencode-settings"');
    expect(html).toContain("Settings");
    expect(html).toContain("formatter");
    expect(html).toContain("mcp (JSON)");
    expect(html).toContain("context7");
    expect(html).not.toContain("Built-in Default changed");
    expect(html).not.toContain("Unsaved changes");
    expect(html).toMatch(/id="settings-opencode-save-btn"[^>]*disabled=""/);
    expect(html).toMatch(/id="settings-opencode-reset-btn"[^>]*disabled=""/);
  });

  it("shows Customized and Default changed states with Save, Reset, and Keep current copy enabled", () => {
    const html = render({
      config: {
        ...baseConfig,
        sections: { opencode: { state: "customized", default_changed: true } },
      },
      sectionDirty: true,
      canReset: true,
      drift: true,
    });

    expect(html).toContain("Default changed");
    expect(html).toContain("Built-in Default changed");
    expect(html).toContain("Keep current copy");
    expect(html).toContain("Unsaved changes");
    expect(html).not.toMatch(/id="settings-opencode-save-btn"[^>]*disabled=""/);
    expect(html).not.toMatch(/id="settings-opencode-reset-btn"[^>]*disabled=""/);
  });

  it("keeps Reset available while a following section has unsaved draft edits", () => {
    const html = render({ sectionDirty: true, canReset: true });
    expect(html).toContain("Following default");
    expect(html).not.toMatch(/id="settings-opencode-reset-btn"[^>]*disabled=""/);
    expect(html).toMatch(/id="settings-opencode-save-btn"[^>]*>/);
  });
});
