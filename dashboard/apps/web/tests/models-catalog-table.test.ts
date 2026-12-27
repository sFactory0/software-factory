import { createElement } from "react";
import { renderToStaticMarkup } from "react-dom/server";
import { describe, expect, it, vi } from "vitest";
import { WritingCatalogTable } from "@/components/settings/writing-catalog-table";
import { WritingReappearedNotice } from "@/components/settings/writing-reappeared-notice";
import {
  builderSectionYaml,
  deriveWritingCatalogRows,
  orderWritingCatalog,
  removeWritingEntry,
  restoreWritingEntry,
  upsertWritingEntry,
  writingCatalogEntries,
  writingEntryProblem,
  type WritingCatalogEntry,
} from "@/lib/agent-config";

const BUILT_IN: WritingCatalogEntry[] = [
  {
    id: "antigravity-helium",
    provider: "antigravity",
    model: "gemini-helium",
    label: "Antigravity · Gemini Helium",
    option_key: "thought_level",
    efforts: ["low", "medium", "high", "xhigh"],
    default_effort: "xhigh",
    options: null,
  },
  {
    id: "codex-luna",
    provider: "codex",
    model: "gpt-6-luna",
    label: "Codex · GPT-6 Luna",
    option_key: "reasoningEffort",
    efforts: ["low", "medium", "high", "xhigh", "max"],
    default_effort: "medium",
    options: null,
  },
  {
    id: "claude-haiku",
    provider: "claudeAgent",
    model: "claude-haiku-5-5",
    label: "Claude · Haiku 5.5",
    option_key: "effort",
    efforts: ["low", "medium"],
    default_effort: "medium",
    options: null,
  },
];
const DEFAULT_SELECTED = "antigravity-helium";
const LOCAL: WritingCatalogEntry = {
  id: "local-model",
  provider: "opencode",
  model: "opencode-go/local",
  label: "Local model",
  option_key: null,
  efforts: [],
  default_effort: null,
  options: null,
};
const ids = (entries: WritingCatalogEntry[]) => entries.map((entry) => entry.id);

function rowsFor(entries: WritingCatalogEntry[], selected = "codex-luna") {
  return deriveWritingCatalogRows({ entries, builtIn: BUILT_IN, selected, defaultSelected: DEFAULT_SELECTED });
}

describe("General → Writing Model catalog table rows", () => {
  it("shows built-in entries that follow the default with Override and Hide, in default order", () => {
    const rows = rowsFor(BUILT_IN, "none");
    expect(rows.map((row) => row.id)).toEqual(ids(BUILT_IN));
    for (const row of rows) {
      expect(row.kind).toBe("built_in");
      expect(row.actions).toEqual(["override", "hide"]);
      expect(row.selected).toBe(false);
    }
    expect(rows[1]?.disabled).toEqual({});
  });

  it("disables Hide for the Built-in Default Writing Model, which the backend refuses to hide", () => {
    const rows = rowsFor(BUILT_IN, DEFAULT_SELECTED);
    expect(rows[0]?.disabled.hide).toBe("The Built-in Default Writing Model cannot be hidden.");
    expect(rows[1]?.disabled.hide).toBeUndefined();
  });

  it("keeps Hide available for the selected Writing Model, which the backend falls back from with a notice", () => {
    const rows = rowsFor(BUILT_IN, "codex-luna");
    expect(rows[1]).toMatchObject({ selected: true, kind: "built_in" });
    expect(rows[1]?.disabled).toEqual({});
  });

  it("marks a built-in entry with changed fields as overridden, and a missing one as hidden", () => {
    const entries = [{ ...BUILT_IN[0], label: "Helium (team)" }, BUILT_IN[2]] as WritingCatalogEntry[];
    const rows = rowsFor(entries);
    expect(rows[0]).toMatchObject({ id: "antigravity-helium", kind: "overridden", label: "Helium (team)" });
    expect(rows[0]?.actions).toEqual(["edit", "revert", "hide"]);
    expect(rows[1]).toMatchObject({ id: "codex-luna", kind: "hidden", entry: null, label: "Codex · GPT-6 Luna" });
    expect(rows[1]?.actions).toEqual(["show"]);
    expect(rows[2]?.kind).toBe("built_in");
  });

  it("lists operator-only entries after the built-in rows, with Edit and Remove", () => {
    const rows = rowsFor([...BUILT_IN, LOCAL]);
    const custom = rows.at(-1);
    expect(custom).toMatchObject({ id: "local-model", kind: "custom", label: "Local model", builtIn: null });
    expect(custom?.actions).toEqual(["edit", "remove"]);
    expect(custom?.disabled).toEqual({});
  });

  it("keeps Remove available for the selected operator-only Writing Model", () => {
    const rows = rowsFor([...BUILT_IN, LOCAL], "local-model");
    expect(rows.at(-1)).toMatchObject({ selected: true });
    expect(rows.at(-1)?.disabled).toEqual({});
  });
});

describe("General → Writing Model catalog table actions", () => {
  it("restores a hidden built-in entry to its default position", () => {
    const current = [BUILT_IN[0], BUILT_IN[2], LOCAL];
    expect(ids(restoreWritingEntry(current, BUILT_IN, "codex-luna"))).toEqual([
      "antigravity-helium",
      "codex-luna",
      "claude-haiku",
      "local-model",
    ]);
  });

  it("reverts an override to the built-in copy in place", () => {
    const overridden = [{ ...BUILT_IN[0], label: "Helium (team)" }, BUILT_IN[1], BUILT_IN[2]] as WritingCatalogEntry[];
    const reverted = restoreWritingEntry(overridden, BUILT_IN, "antigravity-helium");
    expect(reverted).toEqual(BUILT_IN);
    expect(rowsFor(reverted)[0]?.kind).toBe("built_in");
  });

  it("hides a built-in entry and removes an operator-only one", () => {
    const hidden = removeWritingEntry([...BUILT_IN, LOCAL], BUILT_IN, "codex-luna");
    expect(ids(hidden)).toEqual(["antigravity-helium", "claude-haiku", "local-model"]);
    expect(ids(removeWritingEntry(hidden, BUILT_IN, "local-model"))).toEqual(["antigravity-helium", "claude-haiku"]);
  });

  it("replaces an override in place and appends a new custom entry after the built-in rows", () => {
    const override = { ...BUILT_IN[1], label: "Codex · Team" };
    const afterOverride = upsertWritingEntry(BUILT_IN, BUILT_IN, override);
    expect(ids(afterOverride)).toEqual(ids(BUILT_IN));
    expect(afterOverride[1]?.label).toBe("Codex · Team");

    const afterAdd = upsertWritingEntry(afterOverride, BUILT_IN, LOCAL);
    expect(ids(afterAdd).at(-1)).toBe("local-model");
  });

  it("orders a catalog by the Built-in Default, with operator-only entries last", () => {
    const shuffled = [LOCAL, BUILT_IN[2], BUILT_IN[1]];
    expect(ids(orderWritingCatalog(shuffled, BUILT_IN))).toEqual(["codex-luna", "claude-haiku", "local-model"]);
  });

  it("checks that a saved entry has an ID, its required fields, and a new ID when adding", () => {
    expect(writingEntryProblem({ ...LOCAL, id: "  " }, [], BUILT_IN, true)).toBe("Enter an ID.");
    expect(writingEntryProblem({ ...LOCAL, label: "" }, [], BUILT_IN, false)).toBe("Enter a label.");
    expect(writingEntryProblem({ ...LOCAL, id: "codex-luna" }, BUILT_IN, BUILT_IN, true)).toBe(
      '"codex-luna" is a built-in ID. Show it again or override it instead.',
    );
    expect(writingEntryProblem(LOCAL, [LOCAL], BUILT_IN, true)).toBe('"local-model" is already in the catalog.');
    // Editing keeps the ID, so an existing ID is not a conflict.
    expect(writingEntryProblem(LOCAL, [LOCAL], BUILT_IN, false)).toBeNull();
  });

  it("reads only catalog entries from a models.writing value", () => {
    expect(writingCatalogEntries([LOCAL, "bad", null, { label: "no id" }])).toEqual([LOCAL]);
    expect(writingCatalogEntries(undefined)).toEqual([]);
  });
});

describe("Models drift notice scope (interim Builder catalog)", () => {
  it("keeps the Builder half of a models section YAML, without Writing Model entries", () => {
    // The backend writes models with builder first and writing after (yaml.safe_dump, sort_keys=False).
    const sectionYaml = [
      "models:",
      "  builder:",
      "  - provider: codex",
      "    model: gpt-5.4",
      "    label: Codex · Default",
      "  writing:",
      "  - id: codex-luna",
      "    provider: codex",
      "",
    ].join("\n");
    expect(builderSectionYaml(sectionYaml)).toBe(
      ["models:", "  builder:", "  - provider: codex", "    model: gpt-5.4", "    label: Codex · Default"].join("\n"),
    );
    expect(builderSectionYaml("models:\n  builder: []")).toBe("models:\n  builder: []");
  });
});

describe("General → Writing Model catalog table markup", () => {
  it("renders one table with built-in and custom actions, and a single Reset to default", () => {
    const onReset = vi.fn();
    const html = renderToStaticMarkup(createElement(WritingCatalogTable, {
      entries: [BUILT_IN[0], { ...BUILT_IN[1], label: "Codex · Team" }, LOCAL],
      builtIn: BUILT_IN,
      selected: "codex-luna",
      defaultSelected: DEFAULT_SELECTED,
      entrySchema: { type: "object", properties: { id: { type: "string" } } },
      definitions: {},
      canReset: true,
      onChange: vi.fn(),
      onReset,
    }));

    expect(html).toContain('aria-label="Writing Model catalog"');
    expect(html).toContain("Built-in");
    expect(html).toContain("Overridden");
    expect(html).toContain("Custom");
    expect(html).toContain("Local model");
    expect(html).toContain("Override");
    expect(html).toContain("Hide");
    expect(html).toContain("Edit");
    expect(html).toContain("Remove");
    expect(html).toContain("Revert to default");
    expect(html).toContain("Add custom model");
    expect(html.match(/>Reset to default</g)).toHaveLength(1);
    // The Built-in Default cannot be hidden: its Hide button is disabled and names the reason.
    expect(html).toMatch(/disabled=""[^>]*title="The Built-in Default Writing Model cannot be hidden\."/);
    expect(html).not.toContain("Writing Model entry editor");
  });

  it("disables the section Reset when nothing is customized", () => {
    const html = renderToStaticMarkup(createElement(WritingCatalogTable, {
      entries: BUILT_IN,
      builtIn: BUILT_IN,
      selected: "codex-luna",
      defaultSelected: DEFAULT_SELECTED,
      entrySchema: { type: "object", properties: { id: { type: "string" } } },
      definitions: {},
      canReset: false,
      onChange: vi.fn(),
      onReset: vi.fn(),
    }));
    expect(html).toMatch(/disabled=""[^>]*>Reset to default</);
  });
});

describe("General → Writing Model catalog reappearance notice", () => {
  const tableProps = {
    entries: BUILT_IN,
    builtIn: BUILT_IN,
    selected: "codex-luna",
    defaultSelected: DEFAULT_SELECTED,
    entrySchema: { type: "object", properties: { id: { type: "string" } } },
    definitions: {},
    canReset: true,
    onChange: vi.fn(),
    onReset: vi.fn(),
  };
  const hideButtons = (html: string) => html.match(/>Hide<\/button>/g)?.length ?? 0;

  it("names reappeared entries by label, above the table", () => {
    const html = renderToStaticMarkup(createElement(WritingCatalogTable, { ...tableProps, reappeared: ["codex-luna"] }));

    expect(html).toContain("Now in the Built-in Default");
    expect(html).toContain("Codex · GPT-6 Luna");
    expect(html.indexOf("Now in the Built-in Default")).toBeLessThan(html.indexOf('aria-label="Writing Model catalog"'));
  });

  it("falls back to the ID for a reappeared entry the table has no row for", () => {
    const html = renderToStaticMarkup(createElement(WritingCatalogTable, { ...tableProps, reappeared: ["retired-model"] }));

    expect(html).toContain("Now in the Built-in Default");
    expect(html).toContain("retired-model");
  });

  it("shows no notice when the reappeared list is empty or absent", () => {
    const empty = renderToStaticMarkup(createElement(WritingCatalogTable, { ...tableProps, reappeared: [] }));
    const absent = renderToStaticMarkup(createElement(WritingCatalogTable, tableProps));

    expect(empty).not.toContain("Now in the Built-in Default");
    expect(absent).not.toContain("Now in the Built-in Default");
    expect(hideButtons(absent)).toBe(hideButtons(empty));
  });

  it("gives each reappeared entry a Hide action through the table's own row action", () => {
    const withoutNotice = renderToStaticMarkup(createElement(WritingCatalogTable, tableProps));
    const withNotice = renderToStaticMarkup(createElement(WritingCatalogTable, { ...tableProps, reappeared: ["claude-haiku"] }));

    // The notice adds one Hide button for the reappeared entry, on top of the row's own Hide.
    expect(hideButtons(withNotice)).toBe(hideButtons(withoutNotice) + 1);
  });

  it("disables a reappeared Built-in Default Hide and names the reason", () => {
    const html = renderToStaticMarkup(createElement(WritingCatalogTable, { ...tableProps, reappeared: [DEFAULT_SELECTED] }));

    expect(html).toMatch(/disabled=""[^>]*title="The Built-in Default Writing Model cannot be hidden\."[^>]*>Hide<\/button>/);
  });

  it("renders one Hide per entry in the notice and words its state as the Built-in Default, never hidden", () => {
    const html = renderToStaticMarkup(createElement(WritingReappearedNotice, {
      entries: [
        { id: "codex-luna", label: "Codex · GPT-6 Luna", onHide: vi.fn() },
        { id: "claude-haiku", label: "Claude · Haiku 5.5", onHide: vi.fn() },
      ],
    }));

    expect(hideButtons(html)).toBe(2);
    expect(html).toContain("Now in the Built-in Default");
    expect(html).toContain("Codex · GPT-6 Luna");
    expect(html).toContain("Claude · Haiku 5.5");
    expect(html).toContain("General → Writing Model");
    expect(html).not.toMatch(/hidden/i);
  });

  it("renders no notice body when no entries are passed", () => {
    expect(renderToStaticMarkup(createElement(WritingReappearedNotice, { entries: [] }))).toBe("");
  });
});

describe("General → Writing Model catalog addition notice (ADR 0235 decision 8)", () => {
  const NEWCOMER = { id: "codex-next", provider: "codex", model: "gpt-next", label: "Codex · Next" };
  const props = {
    builtIn: [...BUILT_IN, NEWCOMER],
    entries: [...BUILT_IN, { ...NEWCOMER, label: "My next" }],
    selected: "codex-luna",
    defaultSelected: DEFAULT_SELECTED,
    entrySchema: { type: "object", properties: { id: { type: "string" } } },
    definitions: {},
    canReset: true,
    onChange: vi.fn(),
    onReset: vi.fn(),
  };

  it("names the custom entry a newly built-in ID now matches, by its ID and label, above the table", () => {
    const html = renderToStaticMarkup(createElement(WritingCatalogTable, { ...props, shadowed: ["codex-next"] }));

    expect(html).toContain("A custom entry now matches a built-in entry");
    expect(html).toMatch(/role="status"[\s\S]*codex-next<\/span> · My next/);
    expect(html.indexOf("A custom entry now matches a built-in entry")).toBeLessThan(html.indexOf('aria-label="Writing Model catalog"'));
  });

  it("shows no addition notice when no stored addition is shadowed", () => {
    const html = renderToStaticMarkup(createElement(WritingCatalogTable, { ...props, shadowed: [] }));

    expect(html).not.toContain("A custom entry now matches a built-in entry");
    expect(html).not.toContain('role="status"');
  });
});
