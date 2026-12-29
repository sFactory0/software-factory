import { describe, expect, it } from "vitest";
import type { HostConfigItem } from "@dashboard/types";
import type { ModalProfilesState } from "@/lib/dashboard/connections";
import {
  blockedReason,
  evaluateChecklist,
  type ChecklistFacts,
} from "@/lib/dashboard/setup-checklist";

const item = (key: string, patch: Partial<HostConfigItem> = {}): HostConfigItem => ({
  key,
  label: key,
  type: "text",
  secret: false,
  exportable: true,
  section: "connections",
  configured: false,
  source: null,
  updated_at: null,
  value: null,
  ...patch,
});
const stored = { name: "work", environment: "main", default: true, source: "saved", token_id_hint: "…a1b2", token_secret_hint: "…c3d4", updated_at: "x" } as const;

const facts = (patch: { hostStatus?: "idle" | "ready" | "unavailable"; github?: "not_connected" | "connected" | "error"; githubStatus?: "idle" | "ready" | "unavailable"; modal?: Partial<ModalProfilesState> }): ChecklistFacts => ({
  hostConfig: { status: patch.hostStatus ?? "ready", settings: [], credentials: [] },
  modalProfiles: { profiles: [], defaultName: null, status: "ready", ...patch.modal },
  toolsReport: { tools: [], available: false, status: "idle" },
  githubConnection: {
    status: patch.githubStatus ?? "ready",
    view: patch.github === undefined ? null : { connection: { state: patch.github } },
  },
});
const connectionIds = (f: ChecklistFacts) => evaluateChecklist(f).map((e) => e.id).filter((id) => id === "modal-profile" || id === "github");

describe("Connections in the Setup Checklist", () => {
  it("lists both items on a fresh install, Modal first, with titles an operator can act on", () => {
    const entries = evaluateChecklist(facts({ github: "not_connected" }));
    expect(connectionIds(facts({ github: "not_connected" }))).toEqual(["modal-profile", "github"]);
    expect(entries.filter((e) => ["modal-profile", "github"].includes(e.id)).map((e) => e.title)).toEqual([
      "Add a Modal Profile",
      "Connect GitHub",
    ]);
    const modalEntry = entries.find((e) => e.id === "modal-profile");
    expect(modalEntry?.action).toEqual({ label: "Open Modal", href: "/settings?section=modal" });
    expect(modalEntry?.message).toMatch(/Modal section/);
    const githubEntry = entries.find((e) => e.id === "github");
    expect(githubEntry?.action).toEqual({ label: "Open Connections", href: "/settings?section=connections" });
    expect(githubEntry?.message).toMatch(/Connections/);
    expect(githubEntry?.blocks).toEqual([{ id: "repository-catalog", label: "The Repository Catalog and repository pickers" }]);
  });

  it("drops each item once its Connection exists", () => {
    expect(connectionIds(facts({ github: "not_connected", modal: { profiles: [stored], defaultName: "work" } }))).toEqual(["github"]);
    expect(connectionIds(facts({ github: "connected" }))).toEqual(["modal-profile"]);
    expect(connectionIds(facts({ github: "connected", modal: { profiles: [stored], defaultName: "work" } }))).toEqual([]);
  });

  it("keeps Connect GitHub while the connection is pending, errored, or its state has not loaded", () => {
    expect(connectionIds(facts({ github: "error", modal: { profiles: [stored] } }))).toEqual(["github"]);
    expect(connectionIds(facts({ github: undefined, modal: { profiles: [stored] } }))).toEqual(["github"]);
    expect(connectionIds(facts({ githubStatus: "idle", modal: { profiles: [stored] } }))).toEqual([]);
  });

  it("says nothing while a module has not loaded or could not be reached", () => {
    expect(connectionIds(facts({ hostStatus: "idle", githubStatus: "idle", modal: { status: "idle" } }))).toEqual([]);
    expect(connectionIds(facts({ hostStatus: "unavailable", githubStatus: "unavailable", modal: { status: "unavailable" } }))).toEqual([]);
  });

  it("explains each gated feature with the missing item's message and no longer blocks Scratchpad Issues", () => {
    const entries = evaluateChecklist(facts({ github: "not_connected" }));
    expect(blockedReason(entries, "launch-sandbox")).toMatch(/Add a Modal Profile in the Modal section/);
    expect(blockedReason(entries, "repository-catalog")).toMatch(/GitHub Organization Connection in Connections/);
    expect(blockedReason(entries, "scratchpad-issues")).toBeNull();
    const done = evaluateChecklist(facts({ github: "connected", modal: { profiles: [stored] } }));
    for (const feature of ["launch-sandbox", "repository-catalog"]) expect(blockedReason(done, feature)).toBeNull();
  });
});
