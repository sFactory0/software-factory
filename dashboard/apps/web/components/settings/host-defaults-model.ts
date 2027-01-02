import type { HostConfigItem } from "@dashboard/types";
import { CONNECTION_SETTING_KEYS } from "@/lib/dashboard/connections";

/** Help text and placeholders for Host Defaults and sandbox resource rows, keyed by Host Configuration key. */
export const HOST_DEFAULT_HELP: Record<string, { description: string; placeholder: string }> = {
  git_name: { description: "The author name on commits made in newly launched sandboxes.", placeholder: "Ada Lovelace" },
  git_email: { description: "The author email on commits made in newly launched sandboxes.", placeholder: "ada@example.com" },
  timezone: {
    description: "The IANA timezone newly launched sandboxes run in. Until one is saved they run in UTC.",
    placeholder: "Europe/Berlin",
  },
  ssh_public_key: {
    description:
      "The Factory-managed public key new sandboxes accept for SSH. Rotate it to generate a new key pair and view the private key once.",
    placeholder: "No sandbox SSH key has been generated yet.",
  },
  modal_gvisor_cpu_limit: { description: "The most CPU cores a new Modal gVisor sandbox may use.", placeholder: "8" },
  modal_gvisor_memory_limit_gib: { description: "The most memory, in GiB, a new Modal gVisor sandbox may use.", placeholder: "16" },
  modal_vm_cpu_limit: { description: "The most CPU cores a new Modal VM sandbox may use.", placeholder: "8" },
  modal_vm_memory_limit_gib: { description: "The most memory, in GiB, a new Modal VM sandbox may use.", placeholder: "16" },
  openshell_cpu_limit: {
    description: "Leave unset to use the Trusted Device's or gateway's default for new OpenShell sandboxes.",
    placeholder: "Device default",
  },
  openshell_memory_limit_gib: {
    description: "Leave unset to use the Trusted Device's or gateway's default for new OpenShell sandboxes.",
    placeholder: "Device default",
  },
  docker_cloud_size: { description: "CPU and memory come as one pair for each new Docker Cloud sandbox.", placeholder: "" },
};

/** Presentation of the sandbox types the registry declares; the types themselves come from the saved view. */
export const SANDBOX_TYPE_LABELS: Record<string, string> = {
  "modal-gvisor": "Modal gVisor",
  "modal-vm": "Modal VM",
  openshell: "OpenShell (Trusted Device)",
  "docker-cloud": "Docker Cloud",
};

/** The DOM id of a Host Configuration row's input, which search results jump to. */
export const hostSettingElementId = (key: string): string => `settings-host-${key}`;

/** Host Defaults rows: general values that do not depend on a sandbox type and are not Connections. */
export function hostDefaultRows(settings: readonly HostConfigItem[]): HostConfigItem[] {
  return settings.filter(
    (item) =>
      (item.section ?? "general") === "general" && !item.sandbox_type && !CONNECTION_SETTING_KEYS.includes(item.key),
  );
}

/** Sandbox resource rows: each sandbox type's CPU and memory limits, in the order the backend sends them. */
export function sandboxResourceRows(settings: readonly HostConfigItem[]): HostConfigItem[] {
  return settings.filter((item) => item.sandbox_type);
}
