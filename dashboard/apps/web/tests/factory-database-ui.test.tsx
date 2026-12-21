import { createElement, type ReactElement } from "react";
import { renderToStaticMarkup } from "react-dom/server";
import { describe, expect, it, vi } from "vitest";
import { FACTORY_DATABASE_MASK } from "@dashboard/types";
import { FactoryDatabaseTableList } from "@/components/factory-database/table-list";
import { FactoryDatabaseTablePanel, type TablePanelProps } from "@/components/factory-database/table-page-view";
import { CellDetailView, CellPreview, JsonValue } from "@/components/factory-database/cell-value";
import type { CellDetailState } from "@/lib/factory-database-store";
import type { FactoryDatabaseOverview, FactoryDatabaseTablePage } from "@dashboard/types";

const overview: FactoryDatabaseOverview = {
  database: "factory.db",
  tables: [
    { name: "launches", row_count: 1204 },
    { name: "sign_ins", row_count: 3 },
  ],
  limits: { rows_per_page: 50, preview_chars: 200, detail_window_bytes: 65536, response_bytes: 262144 },
};

const page: FactoryDatabaseTablePage = {
  table: "sign_ins",
  row_count: 3,
  columns: [
    { name: "name", type: "TEXT", primary_key: false, masked: false },
    { name: "credentials", type: "TEXT", primary_key: false, masked: true },
  ],
  rows: [
    {
      rowid: 3,
      cells: [
        { kind: "text", value: "Codex main", bytes: 10, truncated: false },
        { kind: "masked" },
      ],
    },
    {
      rowid: 2,
      cells: [
        { kind: "text", value: "a long value", bytes: 900, truncated: true },
        { kind: "json", value: "{\"plan\":\"pro\"}", bytes: 15, truncated: false },
      ],
    },
  ],
  offset: 0,
  limit: 50,
  next_offset: 2,
};

function panelProps(overrides: Partial<TablePanelProps> = {}): TablePanelProps {
  return {
    table: "sign_ins",
    page,
    pageLoading: false,
    canGoPrevious: false,
    details: {},
    onToggleCell: vi.fn(),
    onLoadMore: vi.fn(),
    onPrevious: vi.fn(),
    onNext: vi.fn(),
    ...overrides,
  };
}

function html(element: ReactElement): string {
  return renderToStaticMarkup(element);
}

describe("factory database table list", () => {
  it("lists each table with its row count and marks the selected one", () => {
    const markup = html(
      createElement(FactoryDatabaseTableList, { overview, selected: "launches", loading: false, onSelect: vi.fn() }),
    );
    expect(markup).toContain("launches");
    expect(markup).toContain("1,204");
    expect(markup).toMatch(/aria-pressed="true"[^>]*>|aria-pressed="true"/);
    expect(markup.match(/aria-pressed="true"/g)).toHaveLength(1);
  });

  it("says it is loading before the table list arrives", () => {
    const markup = html(
      createElement(FactoryDatabaseTableList, { overview: null, selected: null, loading: true, onSelect: vi.fn() }),
    );
    expect(markup).toContain("Loading tables");
  });
});

describe("factory database table panel", () => {
  it("asks for a table before anything loads", () => {
    const markup = html(createElement(FactoryDatabaseTablePanel, panelProps({ table: null, page: null })));
    expect(markup).toContain("Choose a table to read its rows.");
  });

  it("shows a loading note while another table's page is still arriving", () => {
    const markup = html(
      createElement(FactoryDatabaseTablePanel, panelProps({ table: "launches", pageLoading: true })),
    );
    expect(markup).toContain("Loading launches");
  });

  it("names the masked columns and shows a masked value as masked", () => {
    const markup = html(createElement(FactoryDatabaseTablePanel, panelProps()));
    expect(markup).toContain("1 masked column");
    expect(markup).toContain('aria-label="masked column"');
    expect(markup).toContain("masked");
    expect(markup).toContain("Codex main");
    expect(markup).toContain("Expand JSON");
    expect(markup).toContain("Show full value");
  });

  it("disables the page controls that have nowhere to go", () => {
    const markup = html(createElement(FactoryDatabaseTablePanel, panelProps({ canGoPrevious: false })));
    const previous = markup.match(/<button[^>]*>Previous<\/button>/)?.[0] ?? "";
    const next = markup.match(/<button[^>]*>Next<\/button>/)?.[0] ?? "";
    // React renders the attribute as disabled="" on a disabled control; the class names carry no attribute.
    expect(previous).toContain(' disabled=""');
    expect(next).not.toContain(' disabled=""');
  });

  it("says so when a table has no rows", () => {
    const markup = html(
      createElement(
        FactoryDatabaseTablePanel,
        panelProps({ page: { ...page, row_count: 0, rows: [], next_offset: null } }),
      ),
    );
    expect(markup).toContain("This table has no rows.");
    expect(markup).toContain("0 rows");
  });
});

describe("factory database cells", () => {
  it("renders null, blobs, and numbers by kind", () => {
    const toggle = vi.fn();
    expect(html(createElement(CellPreview, { cell: { kind: "null" }, open: false, onToggle: toggle }))).toContain("NULL");
    expect(
      html(createElement(CellPreview, { cell: { kind: "blob", bytes: 2048 }, open: false, onToggle: toggle })),
    ).toContain("binary");
    expect(
      html(createElement(CellPreview, { cell: { kind: "integer", value: 42 }, open: false, onToggle: toggle })),
    ).toContain(">42<");
  });

  it("offers to collapse an open value", () => {
    const markup = html(
      createElement(CellPreview, {
        cell: { kind: "json", value: "{}", bytes: 2, truncated: false },
        open: true,
        onToggle: vi.fn(),
      }),
    );
    expect(markup).toContain("Collapse");
    expect(markup).toContain('aria-expanded="true"');
  });

  it("shows a masked string inside a JSON tree as masked", () => {
    const markup = html(createElement(JsonValue, { value: { gh_token: FACTORY_DATABASE_MASK }, depth: 0 }));
    expect(markup).toContain("gh_token");
    expect(markup).toContain("masked");
    expect(markup).not.toContain(FACTORY_DATABASE_MASK);
  });

  it("loads more of a long value only while a next window exists", () => {
    const state: CellDetailState = {
      loading: false,
      detail: {
        table: "launches",
        rowid: 3,
        column: "data_json",
        kind: "text",
        view: "text",
        text: "part one",
        bytes: 200000,
        offset: 0,
        next_offset: 65536,
      },
      text: "part one",
      error: null,
    };
    const markup = html(createElement(CellDetailView, { state, onLoadMore: vi.fn() }));
    expect(markup).toContain("part one");
    expect(markup).toContain("Load more");
  });

  it("reports a value that could not be loaded", () => {
    const markup = html(
      createElement(CellDetailView, {
        state: { loading: false, detail: null, text: "", error: "Upstream timed out." },
        onLoadMore: vi.fn(),
      }),
    );
    expect(markup).toContain('role="alert"');
    expect(markup).toContain("Upstream timed out.");
  });
});
