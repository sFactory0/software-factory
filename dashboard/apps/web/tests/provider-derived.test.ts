import { readdirSync, readFileSync } from "node:fs";
import path from "node:path";
import { createElement } from "react";
import { renderToStaticMarkup } from "react-dom/server";
import { describe, expect, it } from "vitest";
import {
  ProviderManifestSchema,
  QUOTA_PING_PROVIDERS,
  QuotaPolicySchema,
  type QuotaPolicy,
} from "@dashboard/types";
import { LaunchResultModal } from "@/components/modals/launch-result-modal";
import { LaunchSignInPreview } from "@/components/modals/launch-sign-in-preview";
import { ProviderAccountsPanel } from "@/components/sign-ins/provider-accounts-panel";
import { QuotaRefresherForm } from "@/components/settings/quota-refresher-section";
import { createDashboard } from "@/lib/dashboard";
import {
  AUTOMATION_PROVIDERS,
  PROVIDER_LABELS as AUTOMATION_PROVIDER_LABELS,
} from "@/lib/dashboard/automations";
import { emptySignInEligibility } from "@/lib/launch-sign-in-preview";
import { PROVIDER_UI_LIST } from "@/lib/provider-ui";
import { launchSignInText } from "@/lib/sign-ins/selection";
import type { LaunchSignInLine } from "@/lib/sign-ins/types";
import {
  policyRequestBody,
  QUOTA_PROVIDER_LABELS,
  QUOTA_PROVIDERS,
} from "@/lib/quota-policy";
import { usageProviderLabel } from "@/lib/usage";
import { renderWithDashboard } from "./support/render";

const webRoot = path.resolve(import.meta.dirname, "..");
const readWebFile = (relativePath: string) => readFileSync(path.join(webRoot, relativePath), "utf8");

const manifest = ProviderManifestSchema.parse(
  JSON.parse(readFileSync(new URL("./fixtures/provider-manifest.json", import.meta.url), "utf8")),
);
const titleOf = (id: string) => {
  const entry = manifest.find((item) => item.id === id);
  if (!entry) throw new Error(`Missing ${id} in provider manifest`);
  return entry.title;
};

function collectSourceFiles(relativeDir: string): string[] {
  const root = path.join(webRoot, relativeDir);
  let entries;
  try {
    entries = readdirSync(root, { withFileTypes: true });
  } catch (error) {
    if ((error as NodeJS.ErrnoException).code === "ENOENT") return [];
    throw error;
  }
  const files: string[] = [];
  for (const entry of entries) {
    const rel = path.posix.join(relativeDir, entry.name);
    if (entry.isDirectory()) files.push(...collectSourceFiles(rel));
    else if (entry.name.endsWith(".ts") || entry.name.endsWith(".tsx")) files.push(rel);
  }
  return files;
}

describe("Derived quota provider lists and labels agree with the Provider manifest", () => {
  const quotaEntries = manifest.filter((entry) => entry.quota);
  const quotaIds = quotaEntries.map((entry) => entry.id);

  it("derives QUOTA_PROVIDERS, QUOTA_PROVIDER_LABELS, and policyRequestBody ping keys from quota-capable entries", () => {
    expect(QUOTA_PROVIDERS).toEqual(quotaIds);
    expect(QUOTA_PROVIDER_LABELS).toEqual(
      Object.fromEntries(quotaEntries.map((entry) => [entry.id, entry.title])),
    );

    const policy: QuotaPolicy = {
      ping: Object.fromEntries(quotaEntries.map((entry, idx) => [entry.id, idx % 2 === 0])) as QuotaPolicy["ping"],
      interval_minutes: 30,
      no_ping: { enabled: true, start: "00:00", end: "06:00", timezone: "Asia/Kolkata" },
    };
    const body = policyRequestBody(policy);
    expect(Object.keys(body.ping)).toEqual(quotaIds);
    expect(body.ping).toEqual(policy.ping);
  });

  it("pins @dashboard/types QUOTA_PING_PROVIDERS and QuotaPolicySchema ping keys to the manifest", () => {
    expect([...QUOTA_PING_PROVIDERS]).toEqual(quotaIds);
    expect(Object.keys(QuotaPolicySchema.shape.ping.shape).sort()).toEqual([...quotaIds].sort());
  });

  it("renders QuotaRefresherForm ping switches in QUOTA_PROVIDERS order with manifest titles", () => {
    const policy: QuotaPolicy = {
      ping: Object.fromEntries(quotaEntries.map((entry, idx) => [entry.id, idx % 2 === 0])) as QuotaPolicy["ping"],
      interval_minutes: 30,
      no_ping: { enabled: true, start: "00:00", end: "06:00", timezone: "Asia/Kolkata" },
    };
    const html = renderToStaticMarkup(
      createElement(QuotaRefresherForm, {
        policy,
        dirty: false,
        saving: false,
        error: "",
        notice: "",
        onChange: () => undefined,
        onSave: () => undefined,
      }),
    );
    const switches = [...html.matchAll(/<button[^>]*role="switch"[^>]*>/g)].map((m) => m[0]);
    expect(switches.map((s) => s.match(/aria-label="([^"]+)"/)?.[1])).toEqual(
      quotaEntries.map((entry) => `${entry.title} pings`),
    );
  });
});

describe("Derived automation provider lists and labels agree with the Provider manifest", () => {
  const automationEntries = manifest.filter((entry) => entry.automation);

  it("derives AUTOMATION_PROVIDERS and PROVIDER_LABELS from automation-capable entries", () => {
    expect(AUTOMATION_PROVIDERS).toEqual(automationEntries.map((entry) => entry.id));
    expect(AUTOMATION_PROVIDER_LABELS).toEqual(
      Object.fromEntries(automationEntries.map((entry) => [entry.id, entry.title])),
    );
  });
});

describe("Derived usage labels and Provider account panels agree with the Provider manifest", () => {
  it("labels every manifest Provider via usageProviderLabel and falls back safely for unknown and prototype keys", () => {
    for (const entry of manifest) {
      expect(usageProviderLabel(entry.id)).toBe(entry.title);
    }
    for (const key of ["custom", "toString", "valueOf", "constructor", "__proto__"]) {
      expect(usageProviderLabel(key)).toBe(key);
    }
  });

  it("titles each Provider's account panel with the manifest title", () => {
    for (const entry of manifest) {
      const id = entry.id as (typeof PROVIDER_UI_LIST)[number]["id"];
      const html = renderWithDashboard(
        createElement(ProviderAccountsPanel, { provider: id }),
        createDashboard({ initial: { signInAccounts: { accounts: [], providers: [], loaded: true, error: "", busyId: null } } }),
      );
      expect(html).toContain(`${entry.title} accounts</h2>`);
    }
  });
});

describe("Derived launch Sign-in selectors and result lines agree with the Provider manifest", () => {
  it("renders one Sign-in selector per Provider, labelled from the manifest titles, in dashboard order", () => {
    const html = renderToStaticMarkup(
      createElement(LaunchSignInPreview, {
        view: emptySignInEligibility,
        choices: {},
        issues: {},
        disabled: false,
        onChoose: () => undefined,
        onRefresh: () => undefined,
      }),
    );
    const labels = [...html.matchAll(/<legend[^>]*>([^<]+)<\/legend>/g)].map((m) => m[1]);
    expect(labels).toEqual(manifest.map((entry) => `${entry.title} Sign-in`));
  });

  it("renders each launch line with the manifest title", () => {
    const lines: LaunchSignInLine[] = [
      { provider: "codex", sign_in_id: "s-1", name: "Work", reason: null },
      { provider: "claude", sign_in_id: null, name: null, reason: "none_configured" },
    ];
    expect(lines.map(launchSignInText)).toEqual([`${titleOf("codex")} Sign-in: Work`, `${titleOf("claude")} Sign-in: none (No Sign-in configured)`]);

    const result = {
      sandbox_id: "sb-1",
      app_name: "demo",
      sandbox_name: "demo-1",
      t3_port: 3000,
      t3_persist: false,
      cloudflare_enabled: true,
      sops_enabled: false,
      is_vm: false,
      sign_ins: lines,
    };
    const html = renderToStaticMarkup(
      createElement(LaunchResultModal, {
        result,
        logs: [],
        onClose: () => undefined,
        onViewSandboxes: () => undefined,
        onToast: () => undefined,
      }),
    );
    expect(html).toContain(`${titleOf("codex")} Sign-in: Work`);
    expect(html).toContain(`${titleOf("claude")} Sign-in: none (No Sign-in configured)`);
  });
});

describe("Provider modules remain server-safe and free of duplicate label maps", () => {
  const serverSafeModules = [
    "lib/provider-ui.ts",
    "lib/quota-policy.ts",
    "lib/dashboard/automations.ts",
    "lib/dashboard/sign-in-accounts.ts",
    "lib/sign-ins/api.ts",
    "lib/sign-ins/labels.ts",
    "lib/sign-ins/selection.ts",
    "lib/sign-ins/types.ts",
    "lib/usage.ts",
  ];

  it.each(serverSafeModules)("%s has no client directive and no react or component imports", (filePath) => {
    const source = readWebFile(filePath);
    expect(source).not.toMatch(/^\s*["']use client["'];?/m);
    expect(source).not.toMatch(
      /(?:from|import|require\s*\()\s*["'](?:react(?:-dom)?(?:\/[^"']*)?|@\/components\/[^"']*)["']/,
    );
  });

  it("keeps provider label maps declared only in lib/provider-ui.ts and removes hardcoded lists/labels in derived sites", () => {
    const allFiles = ["app", "hooks", "lib", "components"].flatMap(collectSourceFiles);
    const providerId = /(?:codex|claude|antigravity|opencode)/.source;
    const providerTitle = /(?:Codex|Claude|Antigravity|OpenCode)/.source;
    const duplicateLabelPatterns: Array<[string, RegExp]> = [
      [
        "provider label map literal",
        new RegExp(`(?:\\{|,)\\s*["']?${providerId}["']?\\s*:\\s*["']${providerTitle}["']`),
      ],
      [
        "ternary/equality provider label mapping",
        new RegExp(
          `(?:(?:===|!==|==|!=)\\s*["']${providerId}["']|["']${providerId}["']\\s*(?:===|!==|==|!=))\\s*\\?[^;{}]*["']${providerTitle}["']`,
        ),
      ],
      [
        "switch/case provider label mapping",
        new RegExp(`\\bcase\\s+["']${providerId}["']\\s*:\\s*\\{?[^;{}]*["']${providerTitle}["']`),
      ],
      [
        "hardcoded provider <option>",
        new RegExp(
          `<option\\b[^>]*\\bvalue=["']${providerId}["'][^>]*>\\s*(?:\\{\\s*["'])?${providerTitle}(?:["']\\s*\\})?\\s*<\\/option>`,
        ),
      ],
    ];

    for (const filePath of allFiles) {
      if (filePath === "lib/provider-ui.ts") continue;
      const source = readWebFile(filePath);
      for (const [kind, pattern] of duplicateLabelPatterns) {
        expect(source, `unexpected ${kind} in ${filePath}`).not.toMatch(pattern);
      }
    }

    const quotaSource = readWebFile("lib/quota-policy.ts");
    expect(quotaSource).not.toMatch(/QUOTA_PROVIDER_LABELS[^=]*=\s*\{/);
    expect(quotaSource).not.toMatch(/\bping\s*:\s*\{/);

    const automationsSource = readWebFile("lib/dashboard/automations.ts");
    expect(automationsSource).not.toMatch(/AUTOMATION_PROVIDERS[^=]*=\s*\[/);
    expect(automationsSource).not.toMatch(/PROVIDER_LABELS[^=]*=\s*\{/);

    const usageSource = readWebFile("lib/usage.ts");
    expect(usageSource).not.toMatch(/\bPROVIDER_LABELS\b/);

    expect(readWebFile("components/modals/launch-result-modal.tsx")).not.toMatch(/\b(?:Codex|Claude)\s+Sign-in\b/);
    expect(readWebFile("components/settings/quota-refresher-section.tsx")).not.toMatch(/\bQUOTA_PING_PROVIDERS\b/);
  });
});
