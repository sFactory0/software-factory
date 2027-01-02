import { describe, expect, it } from "vitest";
import type { HostConfigItem } from "@dashboard/types";
import type { HostConfigState } from "@/lib/dashboard/host-config";
import {
  blockedReason,
  evaluateChecklist,
  SETUP_CHECKLIST_RULES,
  type ChecklistFacts,
  type ChecklistRule,
} from "@/lib/dashboard/setup-checklist";

const item = (key: string, patch: Partial<HostConfigItem> = {}): HostConfigItem => ({
  key,
  label: key,
  type: "text",
  secret: false,
  exportable: true,
  configured: false,
  source: null,
  updated_at: null,
  value: null,
  ...patch,
});
const saved = (key: string, value = "x") => item(key, { configured: true, source: "saved", value });
const imported = (key: string, value = "x") => item(key, { configured: true, source: "imported", value });
const missingKey = item("ssh_public_key", { managed: true, exportable: false });

// The Connections module has not loaded in these facts, so its rules stay quiet; connections-checklist.test.ts covers them.
// GitHub access is saved here, so these tests stay about the host defaults.
const githubSaved = [saved("gh_org_name", "acme")];
const githubToken = item("gh_token", { secret: true, exportable: false, configured: true, source: "saved", hint: "…wxyz" });
const facts = (settings: HostConfigItem[], status: HostConfigState["status"] = "ready"): ChecklistFacts => ({
  hostConfig: { settings: [...settings, ...githubSaved], credentials: [githubToken], status },
  modalProfiles: { profiles: [], defaultName: null, status: "idle" },
  toolsReport: { tools: [], available: false, status: "idle" },
});
const freshHost = () => [item("git_name"), item("git_email"), item("timezone", { type: "timezone" }), item("tunnel_domain"), missingKey];
const ids = (f: ChecklistFacts) => evaluateChecklist(f).map((entry) => entry.id);

describe("Setup Checklist", () => {
  it("lists everything a fresh Factory Host is missing, in order", () => {
    expect(ids(facts(freshHost()))).toEqual(["git-identity", "timezone", "ssh-public-key"]);
  });

  it("does not ask for a tunnel domain: it matters only once a tunnel token is saved", () => {
    expect(ids(facts(freshHost()))).not.toContain("tunnel-domain");
  });

  it("says nothing before Host Configuration has loaded or when it is unavailable", () => {
    expect(ids(facts(freshHost(), "idle"))).toEqual([]);
    expect(ids(facts(freshHost(), "unavailable"))).toEqual([]);
    expect(ids(facts([]))).toEqual([]);
  });

  it("drops an item once its value is saved or imported from the environment", () => {
    const done = [saved("git_name"), imported("git_email"), saved("timezone"), imported("tunnel_domain"), saved("ssh_public_key", "ssh-ed25519 AAAA software-factory")];
    expect(ids(facts(done))).toEqual([]);
  });

  it("keeps the git identity item until both the name and the email are set", () => {
    const withName = freshHost().map((i) => (i.key === "git_name" ? saved("git_name") : i));
    expect(ids(facts(withName))).toContain("git-identity");
    const withBoth = withName.map((i) => (i.key === "git_email" ? saved("git_email") : i));
    expect(ids(facts(withBoth))).not.toContain("git-identity");
  });

  it("asks for a generated SSH key only when Host Defaults has none", () => {
    const entries = evaluateChecklist(facts([missingKey]));
    expect(entries).toHaveLength(1);
    expect(entries[0]).toMatchObject({ id: "ssh-public-key", blocks: [{ id: "sandbox-ssh" }] });
    expect(evaluateChecklist(facts([saved("ssh_public_key", "ssh-ed25519 AAAA software-factory")]))).toEqual([]);
  });

  it("tells the operator what each item blocks and where to fix it", () => {
    for (const entry of evaluateChecklist(facts(freshHost()))) {
      expect(entry.blocks.length).toBeGreaterThan(0);
      expect(entry.message).toMatch(/\bHost Defaults\b/);
      expect(entry.action.href).toBe("/settings?section=host-defaults");
      expect(entry).not.toHaveProperty("missing");
    }
  });

  it("explains a blocked feature with the message of the item that blocks it, and nothing otherwise", () => {
    const entries = evaluateChecklist(facts(freshHost()));
    expect(blockedReason(entries, "sandbox-timezone")).toMatch(/UTC/);
    expect(blockedReason(entries, "no-such-feature")).toBeNull();
    expect(blockedReason([], "sandbox-timezone")).toBeNull();
  });

  it("is data-driven: a rule registered by a later slice appears without changing the evaluator", () => {
    const extra: ChecklistRule = {
      id: "cloudflare-tunnel",
      title: "Cloudflare tunnel",
      blocks: [{ id: "desktop-links", label: "Desktop links" }],
      message: "Add a tunnel token in Connections.",
      action: { label: "Open Connections", href: "/settings?section=connections" },
      missing: (f) => f.hostConfig.credentials.every((c) => c.key !== "tunnel_token" || !c.configured),
    };
    const entries = evaluateChecklist(facts([]), [...SETUP_CHECKLIST_RULES, extra]);
    expect(entries.map((e) => e.id)).toEqual(["cloudflare-tunnel"]);
    expect(blockedReason(entries, "desktop-links")).toBe("Add a tunnel token in Connections.");
  });
});
