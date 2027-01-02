import type { HostConfigItem } from "@dashboard/types";
import type { ChecklistFacts, ChecklistRule } from "./index";

const action = { label: "Open Host Defaults", href: "/settings?section=host-defaults" };

/** The registered item for `key`, or undefined while Host Configuration has not loaded (so nothing is "missing"). */
function loaded(facts: ChecklistFacts, key: string): HostConfigItem | undefined {
  return facts.hostConfig.status === "ready" ? facts.hostConfig.settings.find((i) => i.key === key) : undefined;
}

const unset = (facts: ChecklistFacts, key: string) => {
  const item = loaded(facts, key);
  return !!item && !item.configured;
};

/**
 * The Host Defaults settings (ADR 0130, decision 3; ADR 0145): none has a maintainer default on a host.
 * The tunnel domain has no rule here: it matters only once a tunnel token (a Connection) is saved, so its
 * rule lives with the Connections (`connections.ts`).
 */
export const hostDefaultRules: readonly ChecklistRule[] = [
  {
    id: "git-identity",
    title: "Git name and email",
    blocks: [{ id: "git-commits", label: "Commit authorship in new sandboxes" }],
    message: "Save a git name and email in Host Defaults so commits made in new sandboxes carry your identity.",
    action,
    missing: (facts) => unset(facts, "git_name") || unset(facts, "git_email"),
  },
  {
    id: "timezone",
    title: "Timezone",
    blocks: [{ id: "sandbox-timezone", label: "Sandbox clock and local times" }],
    message: "New sandboxes run in UTC until you save a timezone in Host Defaults; it starts from your browser's.",
    action,
    missing: (facts) => unset(facts, "timezone"),
  },
  {
    id: "ssh-public-key",
    title: "Sandbox SSH public key",
    blocks: [{ id: "sandbox-ssh", label: "SSH access to your sandboxes" }],
    message:
      "The Factory Host has not generated a sandbox SSH key yet. Generate one in Host Defaults to connect over SSH.",
    action,
    missing: (facts) => loaded(facts, "ssh_public_key")?.configured === false,
  },
];
