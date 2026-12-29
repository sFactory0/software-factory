import type { HostConfigItem } from "@dashboard/types";
import type { ChecklistFacts, ChecklistRule } from "./index";

const action = { label: "Open Connections", href: "/settings?section=connections" };
const modalAction = { label: "Open Modal", href: "/settings?section=modal" };

/** The registered item for `key` in `list`, or undefined while Host Configuration has not loaded (so nothing is "missing"). */
function loaded(facts: ChecklistFacts, list: "settings" | "credentials", key: string): HostConfigItem | undefined {
  return facts.hostConfig.status === "ready" ? facts.hostConfig[list].find((item) => item.key === key) : undefined;
}

const notSaved = (facts: ChecklistFacts, key: string) => {
  const item = loaded(facts, "credentials", key);
  return !!item && !item.configured;
};

/**
 * The Connections that features depend on (ADR 0130, decisions 13 and 14). While a module has not
 * loaded its rule reports nothing, so a slow backend never shows a false "missing".
 */
export const connectionRules: readonly ChecklistRule[] = [
  {
    id: "modal-profile",
    title: "Add a Modal Profile",
    blocks: [{ id: "launch-sandbox", label: "Launching sandboxes" }],
    message:
      "Add a Modal Profile in the Modal section of Factory Settings before launching sandboxes: Modal runs them, and none is saved yet.",
    action: modalAction,
    missing: (facts: ChecklistFacts) => facts.modalProfiles.status === "ready" && facts.modalProfiles.profiles.length === 0,
  },
  {
    id: "github",
    title: "Connect GitHub",
    blocks: [
      { id: "repository-catalog", label: "The Repository Catalog and repository pickers" },
      { id: "scratchpad-issues", label: "Scratchpad and Issues" },
    ],
    message:
      "Create and install a GitHub App under GitHub Organization Connection in Connections to list selected repositories and use the Scratchpad and Issues.",
    action,
    missing: (facts) => {
      const github = facts.githubConnection;
      if (!github || github.status !== "ready") return false;
      return github.view?.connection.state !== "connected";
    },
  },
  {
    id: "tunnel-token",
    title: "Add a Cloudflare tunnel token (optional)",
    blocks: [{ id: "cloudflare-tunnel", label: "Cloudflare Tunnel in sandboxes and desktop links on your own domain" }],
    message:
      "Without a Cloudflare tunnel token, sandboxes start no tunnel and desktop (XFCE) links use localhost. Add the token under Cloudflare tunnel in Connections if you want them on your own domain.",
    action,
    missing: (facts) => notSaved(facts, "tunnel_token"),
  },
  {
    // Only asked for once a token is saved: hosts that use no tunnel never see it as missing.
    id: "tunnel-domain",
    title: "Add the Cloudflare tunnel domain",
    blocks: [{ id: "tunnel-domain-links", label: "Desktop (XFCE) links on your own domain" }],
    message: "A tunnel token is saved but no tunnel domain is. Add the domain under Cloudflare tunnel in Connections so desktop links use it.",
    action,
    missing: (facts) => {
      const token = loaded(facts, "credentials", "tunnel_token");
      const domain = loaded(facts, "settings", "tunnel_domain");
      return !!token?.configured && !!domain && !domain.configured;
    },
  },
  {
    id: "age-key",
    title: "Add the configuration-store decryption key",
    blocks: [{ id: "central-config-store", label: "Encrypted environment files (Central Config Store) in new sandboxes" }],
    message:
      "Without the decryption key, encrypted environment files from the Central Config Store cannot be opened for new sandboxes. Add the age key under Configuration store in Connections if you use them.",
    action,
    missing: (facts) => notSaved(facts, "age_private_key"),
  },
  {
    id: "resource-plane",
    title: "Connect the Resource Plane (optional)",
    blocks: [{ id: "resource-plane-database", label: "Automatic databases and storage for new apps" }],
    message:
      "Without the Resource Plane admin token, new apps get no database or storage. Add the token under Resource Plane in Connections after deploying one.",
    action,
    missing: (facts) => notSaved(facts, "resource_plane_admin_token"),
  },
];
