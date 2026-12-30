import { createElement, isValidElement, type ReactElement } from "react";
import { renderToStaticMarkup } from "react-dom/server";
import { describe, expect, it, vi } from "vitest";
import type { SkillsView } from "@dashboard/types";
import { SkillsWorkspace, type SkillsWorkspaceProps } from "@/components/skills/skills-workspace";
import { defaultSkillMessage, visibleSkills, type SkillsState } from "@/lib/skills-store";

const markdown = `---
name: run-project
description: Run a project.
---

# Run Project

- **Bold** step
`;
const view: SkillsView = {
  repository: "acme/config",
  path: "skills/",
  branch: "main",
  head_sha: "abcdef1234567890",
  seeded: false,
  validation_errors: [],
  skills: [
    {
      name: "run-project",
      files: [
        { path: "skills/run-project/SKILL.md", name: "SKILL.md", content: markdown, binary: false, size: markdown.length },
        { path: "skills/run-project/agents/openai.yaml", name: "agents/openai.yaml", content: "policy:\n", binary: false, size: 8 },
      ],
    },
    {
      name: "report-bug",
      files: [
        { path: "skills/report-bug/SKILL.md", name: "SKILL.md", content: "# Report\n", binary: false, size: 9 },
      ],
    },
  ],
};

function state(patch: Partial<SkillsState> = {}): SkillsState {
  const base: SkillsState = {
    snapshot: view,
    loading: false,
    committing: false,
    error: null,
    conflict: null,
    validationErrors: [],
    committedNotice: null,
    selectedSkill: "run-project",
    selectedPath: "skills/run-project/SKILL.md",
    drafts: { "skills/run-project/SKILL.md": `${markdown}- **new line**\n` },
    deleted: [],
    localSkills: [],
    commitMessage: defaultSkillMessage("run-project"),
    ...patch,
  };
  return base;
}

function props(patch: Partial<SkillsState> = {}): SkillsWorkspaceProps {
  const value = state(patch);
  return {
    ...value,
    skills: visibleSkills(value),
    onReload: vi.fn(),
    onSelectSkill: vi.fn(),
    onSelectPath: vi.fn(),
    onEditFile: vi.fn(),
    onAddFile: vi.fn(() => true),
    onRemoveFile: vi.fn(),
    onResetFile: vi.fn(),
    onCreateSkill: vi.fn(() => true),
    onDeleteSkill: vi.fn(),
    onDiscardSkillChanges: vi.fn(),
    onUpdateCommitMessage: vi.fn(),
    onCommit: vi.fn(),
  };
}

const html = (patch: Partial<SkillsState> = {}) => renderToStaticMarkup(createElement(SkillsWorkspace, props(patch)));

type Element = ReactElement<Record<string, unknown>>;
function findAll(node: unknown, match: (element: Element) => boolean): Element[] {
  if (Array.isArray(node)) return node.flatMap((child) => findAll(child, match));
  if (!isValidElement<Record<string, unknown>>(node)) return [];
  return [...(match(node) ? [node] : []), ...findAll(node.props.children, match)];
}

function textOf(node: unknown): string {
  if (typeof node === "string" || typeof node === "number") return String(node);
  if (Array.isArray(node)) return node.map(textOf).join("");
  if (isValidElement<Record<string, unknown>>(node)) return textOf(node.props.children);
  return "";
}

describe("Skills page workspace", () => {
  it("lists skills and files, renders Markdown preview, raw editor and committed line diff", () => {
    const markup = html();
    expect(markup).toContain("Shared Agent Skills");
    expect(markup).toContain("run-project");
    expect(markup).toContain("report-bug");
    expect(markup).toContain("agents/openai.yaml");
    expect(markup).toContain('aria-label="Markdown preview"');
    expect(markup).toContain("<h1>Run Project</h1>");
    expect(markup).toContain("<strong>Bold</strong>");
    expect(markup).toContain("<strong>new line</strong>");
    expect(markup).toContain(`aria-label="Editor for SKILL.md"`);
    expect(markup).toContain(`aria-label="Line diff"`);
    expect(markup).toContain("--- committed");
    expect(markup).toContain("+++ working");
    expect(markup).toContain("+ - **new line**");
    expect(markup).toContain("Commit skill");
    expect(markup).toContain("Update run-project skill");
  });

  it("shows the raw editor without Markdown preview for other text files", () => {
    const markup = html({ selectedPath: "skills/run-project/agents/openai.yaml", drafts: {} });
    expect(markup).toContain("policy:");
    expect(markup).not.toContain('aria-label="Markdown preview"');
    expect(markup).toContain('aria-label="Line diff"');
  });

  it("shows the stale conflict notice and validation errors", () => {
    const markup = html({
      conflict: "The config repository changed since you loaded the skills.",
      validationErrors: ["skills/run-project/SKILL.md: missing YAML frontmatter"],
    });
    expect(markup).toContain("Conflict: the config repository moved.");
    expect(markup).toContain("Reload latest commit");
    expect(markup).toContain("missing YAML frontmatter");
    expect(markup).toContain("The skill was not committed.");
  });

  it("wires the reload, delete and commit handlers to the operator controls", () => {
    const value = props();
    const tree = SkillsWorkspace(value);
    const buttons = findAll(tree, (element) => element.type === "button");
    const commit = buttons.find((button) => textOf(button.props.children).includes("Commit skill"));
    expect(commit).toBeTruthy();
    (commit!.props.onClick as () => void)();
    expect(value.onCommit).toHaveBeenCalled();

    const reload = buttons.find((button) => textOf(button.props.children).includes("Refresh"));
    (reload!.props.onClick as () => void)();
    expect(value.onReload).toHaveBeenCalled();

    const deleteSkill = buttons.find((button) => button.props["aria-label"] === "Delete skill report-bug");
    (deleteSkill!.props.onClick as () => void)();
    expect(value.onDeleteSkill).toHaveBeenCalledWith("report-bug");
  });
});
