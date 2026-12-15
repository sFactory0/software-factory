import { createElement, isValidElement, type ReactElement } from "react";
import { renderToStaticMarkup } from "react-dom/server";
import { beforeEach, describe, expect, it, vi } from "vitest";
import { ModalImportReportView } from "@/components/sign-ins/modal-import-control";
import { RECOVER_HINT } from "@/lib/sign-ins/labels";
import { PROVIDER_UI_LIST } from "@/lib/provider-ui";

const nav = vi.hoisted(() => ({ search: "", pathname: "/settings", replace: vi.fn() }));
vi.mock("next/navigation", () => ({
  usePathname: () => nav.pathname,
  useSearchParams: () => new URLSearchParams(nav.search),
  useRouter: () => ({ replace: nav.replace, push: vi.fn() }),
}));

import SettingsPage from "@/app/settings/page";
import { ProviderTabList, nextProviderTabId } from "@/components/provider-tab-list";
import { PROVIDER_TABS, providerTabHref, resolveProviderTab } from "@/components/provider-tabs";
import { ProvidersSection } from "@/components/settings/providers-section";
import { createDashboard } from "@/lib/dashboard";
import { account, attempt, lease, loadedSignIns, signIn } from "./support/sign-ins";
import { renderWithDashboard } from "./support/render";

/** One account per Provider, each with its own name, so a test can tell which tab mounted. */
const accountsByProvider = [
  account({ id: "a-codex", provider: "codex", name: "Codex Work" }),
  account({ id: "a-claude", provider: "claude", name: "Claude Work", identity: "claude@example.test", sign_ins: [signIn({ id: "s-claude" })] }),
  account({
    id: "a-agy",
    provider: "antigravity",
    name: "Antigravity Work",
    identity: "agy@example.test",
    identity_label: "email",
    sharing: "shared",
    sign_ins: [signIn({ id: "s-agy", name: "Shared", leases: [lease("Sandbox one"), lease("Automation run 7")] })],
  }),
  account({
    id: "a-oc",
    provider: "opencode",
    name: "OpenCode Go",
    identity: null,
    identity_label: null,
    sharing: "shared",
    sign_ins: [signIn({ id: "s-oc", name: "Go key", state: "ready", detail: "Ready", account_hint: "wxyz" })],
  }),
];

const dashboard = () => createDashboard({ initial: { signInAccounts: loadedSignIns(accountsByProvider) } });
const render = (search: string) => {
  nav.pathname = "/settings";
  nav.search = search.startsWith("section=") ? search : `section=providers&${search}`;
  return renderWithDashboard(createElement(SettingsPage), dashboard());
};

const HEADINGS = {
  codex: "Codex accounts",
  claude: "Claude accounts",
  antigravity: "Antigravity accounts",
  opencode: "OpenCode accounts",
} as const;

beforeEach(() => nav.replace.mockClear());

describe("Providers tab registry", () => {
  it("lists Codex, Claude, Antigravity, and OpenCode in dashboard order, with no Factory Host tab", () => {
    expect(PROVIDER_TABS.map((tab) => [tab.id, tab.label])).toEqual([
      ["codex", "Codex"],
      ["claude", "Claude"],
      ["antigravity", "Antigravity"],
      ["opencode", "OpenCode"],
    ]);
    expect(PROVIDER_TABS.map((tab) => tab.id)).toEqual(PROVIDER_UI_LIST.map((entry) => entry.id));
  });

  it("selects by the provider query and falls back to Codex for a missing or unknown value", () => {
    for (const id of ["codex", "claude", "antigravity", "opencode"]) expect(resolveProviderTab(id).id).toBe(id);
    for (const value of [null, undefined, "", "unknown", "CODEX", "host"]) expect(resolveProviderTab(value).id).toBe("codex");
    expect(providerTabHref("claude")).toBe("/settings?section=providers&provider=claude");
    expect(providerTabHref("opencode")).toBe("/settings?section=providers&provider=opencode");
  });
});

describe("Providers under Factory Settings", () => {
  it("shows the Providers heading and an accessible tablist with four tabs and the selected one", () => {
    const html = render("provider=claude");
    expect(html).toContain('id="settings-providers"');
    expect(html).toContain(">Providers</h2>");
    expect(html.match(/role="tab"/g)).toHaveLength(4);
    expect(html).toMatch(/id="provider-tab-claude"[^>]*aria-selected="true"/);
    expect(html).toMatch(/id="provider-tab-codex"[^>]*aria-selected="false"/);
    expect(html).toMatch(/id="provider-tab-claude"[^>]*tabindex="0"/);
    expect(html).toMatch(/id="provider-tab-codex"[^>]*tabindex="-1"/);
    expect(html).toContain('aria-labelledby="provider-tab-claude"');
    expect(html).not.toContain('id="provider-tab-host"');
  });

  it.each(Object.entries(HEADINGS))("mounts only the %s tab's accounts when ?provider selects it", (id, heading) => {
    const html = render(`provider=${id}`);
    expect(html).toContain(`>${heading}</h2>`);
    for (const [other, otherHeading] of Object.entries(HEADINGS)) {
      if (other !== id) expect(html).not.toContain(`${otherHeading}</h2>`);
    }
  });

  it.each(["", "provider=nope", "other=1"])("falls back to the Codex tab for %j", (search) => {
    const html = render(search);
    expect(html).toContain(">Codex accounts</h2>");
    expect(html).toMatch(/id="provider-tab-codex"[^>]*aria-selected="true"/);
    expect(html).not.toContain("Claude accounts</h2>");
  });

  it("offers no Modal Profile selector and no pool controls on any Provider tab", () => {
    for (const { id } of PROVIDER_TABS) {
      const html = render(`provider=${id}`);
      expect(html).not.toContain("modal-profile");
      expect(html).not.toContain("Modal Profile");
      expect(html).not.toMatch(/Sign-ins A|Sign-in B|A\/B\/C/);
    }
  });
});

describe("Saved Modal login import control", () => {
  it("appears only on the Codex and Claude tabs", () => {
    for (const id of ["codex", "claude", "antigravity", "opencode"]) {
      const html = render(`provider=${id}`);
      expect(html.includes("Import saved Modal logins")).toBe(id === "codex" || id === "claude");
    }
  });

  it("lists imported, already-present and skipped names, volumes, reasons and counts", () => {
    const html = renderToStaticMarkup(
      createElement(ModalImportReportView, {
        report: {
          imported: [{ provider: "codex", volume: "codex-a", account: "work@example.test" }],
          already_present: [{ provider: "claude", volume: "claude-b", account: "claude@example.test" }],
          skipped: [
            { provider: "codex", volume: "codex-b", reason: "in_use" },
            { provider: "claude", volume: "claude-a", reason: "no_saved_login" },
          ],
          counts: { imported: 1, already_present: 1, skipped: 2 },
        },
      }),
    );
    expect(html).toContain("Imported 1 · Already present 1 · Skipped 2");
    expect(html).toContain("Codex · codex-a — work@example.test");
    expect(html).toContain("Claude · claude-b — claude@example.test");
    expect(html).toContain("Codex · codex-b — In use by a sandbox or run");
    expect(html).toContain("Claude · claude-a — No saved login");
  });
});

describe("Provider cards from the account shape", () => {
  it("renders each Provider's accounts with their names, identities, and Sign-in names", () => {
    expect(render("provider=codex")).toContain("Codex Work");
    expect(render("provider=codex")).toContain("work@example.test");
    expect(render("provider=claude")).toContain("claude@example.test");
    const antigravity = render("provider=antigravity");
    expect(antigravity).toContain("Antigravity Work");
    expect(antigravity).toContain("agy@example.test");
    expect(render("provider=opencode")).toContain("OpenCode Go");
  });

  it("shows each Sign-in's state and lease labels from the account shape", () => {
    const html = render("provider=antigravity");
    expect(html).toContain("Shared by 2 consumers");
    expect(html).toContain("In use by Sandbox one");
    expect(html).toContain("In use by Automation run 7");
  });

  it("states an unknown held Sign-in and says how to recover it", () => {
    const html = (() => {
      nav.pathname = "/settings";
      nav.search = "section=providers&provider=codex";
      return renderWithDashboard(createElement(SettingsPage), createDashboard({
        initial: {
          signInAccounts: loadedSignIns([
            account({ sign_ins: [signIn({ id: "held", name: "Sign-in 2", state: "unknown", eligible: false, reason: "unknown_held", detail: "Unknown (held until recovered)", leases: [lease("Sandbox two", "held")] })] }),
          ]),
        },
      }));
    })();
    expect(html).toContain("Unknown (held)");
    expect(html).toContain(RECOVER_HINT);
    expect(html).toContain("Held by Sandbox two");
  });

  it("lists the primary account first, whatever order the backend sent", () => {
    nav.pathname = "/settings";
    nav.search = "section=providers&provider=codex";
    const html = renderWithDashboard(createElement(SettingsPage), createDashboard({
      initial: {
        signInAccounts: loadedSignIns([
          account({ id: "second", name: "Second", primary: false }),
          account({ id: "first", name: "First", primary: true }),
        ]),
      },
    }));
    expect(html.indexOf('aria-label="First account"')).toBeGreaterThan(-1);
    expect(html.indexOf('aria-label="First account"')).toBeLessThan(html.indexOf('aria-label="Second account"'));
  });

  it("shows the attempt-in-progress copy for a Sign-in that is logging in", () => {
    nav.pathname = "/settings";
    nav.search = "section=providers&provider=claude";
    const html = renderWithDashboard(createElement(SettingsPage), createDashboard({
      initial: {
        signInAccounts: loadedSignIns([
          account({
            id: "a-login",
            provider: "claude",
            name: "Claude Login",
            sign_ins: [signIn({ id: "s-login", name: "Sign-in 1", state: "unsigned", detail: "Not signed in", login: attempt({ authorization_url: "https://claude.example.test/authorize" }) })],
          }),
        ]),
      },
    }));
    expect(html).toContain("Signing in");
    expect(html).toContain("Authorization code (code#state)");
    expect(html).toContain("Cancel sign-in");
  });
});

/** The component functions use no React hooks of their own, so their element trees can be read without a DOM. */
type Element = ReactElement<Record<string, unknown>>;
function findAll(node: unknown, match: (element: Element) => boolean): Element[] {
  if (Array.isArray(node)) return node.flatMap((child) => findAll(child, match));
  if (!isValidElement<Record<string, unknown>>(node)) return [];
  return [...(match(node) ? [node] : []), ...findAll(node.props.children, match)];
}

describe("Providers tab switching", () => {
  it("replaces the Settings URL without scrolling or a history entry, and ignores the already selected tab", () => {
    nav.search = "section=providers&provider=codex";
    const list = findAll(ProvidersSection(), (element) => element.type === ProviderTabList)[0];
    const onSelect = list.props.onSelect as (id: string) => void;
    onSelect("codex");
    expect(nav.replace).not.toHaveBeenCalled();
    onSelect("opencode");
    expect(nav.replace).toHaveBeenCalledExactlyOnceWith("/settings?section=providers&provider=opencode", { scroll: false });
  });

  it("selects a tab on click and moves with arrow, Home, and End keys wrapping at both ends", () => {
    const onSelect = vi.fn();
    const list = ProviderTabList({ activeId: "codex", onSelect });
    const tabs = findAll(list, (element) => element.props.role === "tab");
    expect(tabs.map((tab) => tab.props.id)).toEqual(["provider-tab-codex", "provider-tab-claude", "provider-tab-antigravity", "provider-tab-opencode"]);
    (tabs[1].props.onClick as () => void)();
    expect(onSelect).toHaveBeenLastCalledWith("claude");

    expect(nextProviderTabId("codex", "ArrowRight")).toBe("claude");
    expect(nextProviderTabId("opencode", "ArrowRight")).toBe("codex");
    expect(nextProviderTabId("codex", "ArrowLeft")).toBe("opencode");
    expect(nextProviderTabId("claude", "Home")).toBe("codex");
    expect(nextProviderTabId("claude", "End")).toBe("opencode");
    expect(nextProviderTabId("claude", "Enter")).toBeNull();

    const focus = vi.fn();
    const preventDefault = vi.fn();
    const onKeyDown = (list as Element).props.onKeyDown as (event: unknown) => void;
    onKeyDown({ key: "ArrowRight", preventDefault, currentTarget: { querySelector: () => ({ focus }) } });
    expect(onSelect).toHaveBeenLastCalledWith("claude");
    expect(preventDefault).toHaveBeenCalled();
    expect(focus).toHaveBeenCalled();
    onSelect.mockClear();
    onKeyDown({ key: "a", preventDefault: vi.fn(), currentTarget: {} });
    expect(onSelect).not.toHaveBeenCalled();
  });
});
