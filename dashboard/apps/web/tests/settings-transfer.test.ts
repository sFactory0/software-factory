import { createElement } from "react";
import { afterEach, describe, expect, it, vi } from "vitest";
import type { SettingsTransferPreview } from "@dashboard/types";
import { createSettingsTransfer, defaultSelection } from "@/lib/dashboard/settings-transfer";
import { BackupTransferSection, showValue } from "@/components/settings/backup-transfer-section";
import { createDashboard } from "@/lib/dashboard";
import { renderWithDashboard } from "./support/render";

const section = (id: string, status: "new" | "changed" | "unchanged", patch = {}) => ({
  id,
  label: id,
  status,
  fields: [],
  skipped: [],
  warnings: [],
  ...patch,
});
const preview = (...sections: ReturnType<typeof section>[]): SettingsTransferPreview => ({
  schema_version: 1,
  sections,
  ignored_sections: [],
});

const stubFetch = (handler: (url: string, init?: RequestInit) => Response | Promise<Response>) => {
  const fetchMock = vi.fn(async (url: string, init?: RequestInit) => handler(url, init));
  vi.stubGlobal("fetch", fetchMock);
  return fetchMock;
};
const FILE = JSON.stringify({ kind: "software-factory-settings-export", schema_version: 1, sections: {} });

afterEach(() => vi.unstubAllGlobals());

function setup(initial = {}) {
  const notify = vi.fn();
  const download = vi.fn();
  return { notify, download, transfer: createSettingsTransfer({ notify, download }, initial) };
}

describe("exporting settings", () => {
  it("downloads exactly what the backend returned and says so", async () => {
    const body = { kind: "software-factory-settings-export", schema_version: 1, sections: { host_settings: { git_name: "Ada" } } };
    const fetchMock = stubFetch(() => Response.json(body));
    const { transfer, download, notify } = setup();
    await transfer.exportSettings();
    expect(fetchMock).toHaveBeenCalledWith("/api/settings-transfer/export", { cache: "no-store" });
    expect(download).toHaveBeenCalledWith("software-factory-settings.json", JSON.stringify(body, null, 2) + "\n");
    expect(notify).toHaveBeenCalledWith("Settings Export downloaded.", "success");
    expect(transfer.snapshot().exporting).toBe(false);
  });

  it("reports a failed export without downloading anything", async () => {
    stubFetch(() => Response.json({ detail: "Settings Export is temporarily unavailable." }, { status: 503 }));
    const { transfer, download, notify } = setup();
    await transfer.exportSettings();
    expect(download).not.toHaveBeenCalled();
    expect(notify).toHaveBeenCalledWith("Exporting settings failed: Settings Export is temporarily unavailable.", "error");
    expect(transfer.snapshot().exporting).toBe(false);
  });
});

describe("importing settings", () => {
  it("previews a chosen file and ticks the sections that would change something", async () => {
    const fetchMock = stubFetch(() => Response.json(preview(section("host_settings", "new"), section("quota_refresher", "unchanged"))));
    const { transfer } = setup();
    await transfer.choose("mine.json", FILE);
    const [url, init] = fetchMock.mock.calls[0];
    expect(url).toBe("/api/settings-transfer/preview");
    expect(JSON.parse(String(init?.body))).toEqual({ document: JSON.parse(FILE) });
    expect(transfer.snapshot()).toMatchObject({ phase: "previewed", fileName: "mine.json", selected: ["host_settings"] });
  });

  it("refuses a file that is not JSON without calling the backend", async () => {
    const fetchMock = stubFetch(() => Response.json({}));
    const { transfer } = setup();
    await transfer.choose("notes.txt", "hello");
    expect(fetchMock).not.toHaveBeenCalled();
    expect(transfer.snapshot()).toMatchObject({ phase: "idle", error: "That file is not valid JSON." });
  });

  it("shows the backend's reason when it refuses a file, such as a newer schema version", async () => {
    stubFetch(() => Response.json({ detail: "This file uses schema version 9. Update this Factory, then import again." }, { status: 422 }));
    const { transfer } = setup();
    await transfer.choose("new.json", FILE);
    expect(transfer.snapshot().phase).toBe("idle");
    expect(transfer.snapshot().error).toContain("Update this Factory");
  });

  it("applies only the ticked sections and reports each outcome", async () => {
    const applied = { sections: [{ ...section("host_settings", "new"), outcome: "applied" }] };
    const fetchMock = stubFetch((url) =>
      url.endsWith("/preview")
        ? Response.json(preview(section("host_settings", "new"), section("quota_refresher", "changed")))
        : Response.json(applied),
    );
    const { transfer, notify } = setup();
    await transfer.choose("mine.json", FILE);
    transfer.toggle("quota_refresher");
    await transfer.apply();
    const [url, init] = fetchMock.mock.calls[1];
    expect(url).toBe("/api/settings-transfer/apply");
    expect(JSON.parse(String(init?.body))).toEqual({ document: JSON.parse(FILE), sections: ["host_settings"] });
    expect(transfer.snapshot().phase).toBe("applied");
    expect(notify).toHaveBeenCalledWith("Settings imported.", "success");
  });

  it("flags a section that could not be saved", async () => {
    stubFetch((url) =>
      url.endsWith("/preview")
        ? Response.json(preview(section("host_settings", "new")))
        : Response.json({ sections: [{ ...section("host_settings", "new"), outcome: "failed" }] }),
    );
    const { transfer, notify } = setup();
    await transfer.choose("mine.json", FILE);
    await transfer.apply();
    expect(notify).toHaveBeenCalledWith("1 section could not be imported.", "error");
  });

  it("keeps the file chosen when applying fails, so it can be retried", async () => {
    stubFetch((url) =>
      url.endsWith("/preview")
        ? Response.json(preview(section("host_settings", "new")))
        : Response.json({ detail: "Settings Export is temporarily unavailable." }, { status: 503 }),
    );
    const { transfer } = setup();
    await transfer.choose("mine.json", FILE);
    await transfer.apply();
    expect(transfer.snapshot()).toMatchObject({ phase: "previewed", error: "Settings Export is temporarily unavailable." });
  });

  it("does nothing when no section is ticked, and reset forgets the file", async () => {
    const fetchMock = stubFetch(() => Response.json(preview(section("quota_refresher", "unchanged"))));
    const { transfer } = setup();
    await transfer.choose("mine.json", FILE);
    await transfer.apply();
    expect(fetchMock).toHaveBeenCalledTimes(1);
    transfer.reset();
    expect(transfer.snapshot()).toMatchObject({ phase: "idle", fileName: null, preview: null, selected: [] });
  });

  it("selects nothing by default for an unchanged file", () => {
    expect(defaultSelection(preview(section("a", "unchanged")))).toEqual([]);
  });
});

function render(initial = {}) {
  return renderWithDashboard(createElement(BackupTransferSection), createDashboard({ initial: { settingsTransfer: initial } }));
}

describe("Backup and Transfer section", () => {
  it("offers the export and the import, says a Settings Export carries no credential, and has no Credentials Transfer", () => {
    const html = render();
    expect(html).toContain('id="settings-export-btn"');
    expect(html).toContain('id="settings-import-file"');
    expect(html).toMatch(/never contains a Connection or a Sign-in/);
    expect(html).not.toContain("Credentials Transfer");
    expect(html).not.toContain('id="settings-credentials-transfer"');
  });

  it("lists each section with its status, differences, skipped fields with reasons, and warnings", () => {
    const html = render({
      phase: "previewed",
      fileName: "mine.json",
      selected: ["factory_settings"],
      preview: preview(
        section("host_settings", "unchanged", { label: "Host defaults" }),
        section("factory_settings", "changed", {
          label: "Writing Model and prompts",
          fields: [{ key: "writing_model", label: "Writing Model", current: "A", incoming: "B", change: "changed" }],
          skipped: [{ field: "Default Repository", reason: "Connect GitHub and refresh the Repository Catalog, then import again." }],
          warnings: ["Codex: sign-in required."],
        }),
      ),
    });
    expect(html).toContain("mine.json");
    expect(html).toMatch(/Host defaults[\s\S]*Unchanged/);
    expect(html).toMatch(/A → <span[^>]*>B<\/span>/);
    expect(html).toContain("Skipped Default Repository:");
    expect(html).toContain("Connect GitHub and refresh the Repository Catalog, then import again.");
    expect(html).toContain("Warning: Codex: sign-in required.");
    const unchanged = html.match(/<input id="settings-import-host_settings"[^>]*>/)?.[0] ?? "";
    expect(unchanged).toContain("disabled");
    expect(html.match(/<input id="settings-import-factory_settings"[^>]*>/)?.[0]).toContain("checked");
  });

  it("shows what was imported after an apply", () => {
    const html = render({
      phase: "applied",
      fileName: "mine.json",
      result: { sections: [{ ...section("host_settings", "new", { label: "Host defaults" }), outcome: "applied" }] },
    });
    expect(html).toContain("Imported");
    expect(html).not.toContain("settings-import-apply-btn");
  });
});

describe("showValue", () => {
  it("reads switches, absences and long text for the operator", () => {
    expect(showValue(true)).toBe("On");
    expect(showValue(false)).toBe("Off");
    expect(showValue(null)).toBe("Not set");
    expect(showValue(null, "Built-in default")).toBe("Built-in default");
    expect(showValue("x".repeat(200))).toHaveLength(81);
  });
});
