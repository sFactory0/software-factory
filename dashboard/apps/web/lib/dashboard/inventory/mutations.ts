import type { SandboxSummary, SnapshotSummary } from "@dashboard/types";
import { extractApiError } from "@/lib/format";
import type { Core } from "./types";

const message = (err: unknown) => (err instanceof Error ? err.message : String(err));

export interface Mutations {
  terminateSandbox(sandbox: SandboxSummary): Promise<void>;
  deleteSnapshotRecord(snapshot: SnapshotSummary): Promise<void>;
  recordPairUrl(sandboxId: string, url: string): void;
}

/**
 * Changes to what exists: each asks first where it destroys something, reports the result, and
 * refreshes every list afterwards so no caller can forget to.
 */
export function createMutations(
  { store, deps }: Core,
  reload: (options: { silent: boolean }) => Promise<void>,
): Mutations {
  const { notify, confirm } = deps;

  async function terminateSandbox(sandbox: SandboxSummary) {
    const accepted = await confirm({
      title: "Terminate Sandbox",
      message: `Are you sure you want to terminate sandbox ${sandbox.name ? `${sandbox.name} (${sandbox.id})` : sandbox.id}?`,
      confirmLabel: "Terminate",
      destructive: true,
    });
    if (!accepted) return;
    try {
      const profileParam = sandbox.profile ? `?profile=${encodeURIComponent(sandbox.profile)}` : "";
      const res = await fetch(`/api/sandboxes/${encodeURIComponent(sandbox.id)}/terminate${profileParam}`, {
        method: "POST",
      });
      if (!res.ok) throw new Error((await extractApiError(res, "Termination failed")).message);
      notify(`Sandbox ${sandbox.id} terminated.`);
      store.update((state) => {
        if (!(sandbox.id in state.sandboxCosts)) return state;
        const sandboxCosts = { ...state.sandboxCosts };
        delete sandboxCosts[sandbox.id];
        return { ...state, sandboxCosts };
      });
      await reload({ silent: false });
    } catch (err) {
      notify(`Error terminating sandbox: ${message(err)}`, "error");
    }
  }

  async function deleteSnapshotRecord(snapshot: SnapshotSummary) {
    const accepted = await confirm({
      title: "Remove Snapshot Record",
      message: `Remove snapshot record ${snapshot.image_id} from the registry?`,
      confirmLabel: "Remove",
      destructive: true,
    });
    if (!accepted) return;
    try {
      const res = await fetch(`/api/snapshots/${encodeURIComponent(snapshot.image_id)}`, { method: "DELETE" });
      if (!res.ok) throw new Error((await extractApiError(res)).message);
      notify("Snapshot record removed.");
      await reload({ silent: false });
    } catch (err) {
      notify(`Error deleting snapshot record: ${message(err)}`, "error");
    }
  }

  return {
    terminateSandbox,
    deleteSnapshotRecord,
    recordPairUrl: (sandboxId, url) =>
      store.update((state) => ({
        ...state,
        sandboxes: state.sandboxes.map((item) =>
          item.id === sandboxId ? { ...item, t3_pair_url: url } : item,
        ),
      })),
  };
}
