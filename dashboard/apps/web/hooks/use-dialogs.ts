import { createContext, useContext } from "react";
import type { SandboxSummary } from "@dashboard/types";
import type { SnapshotTarget } from "@/components/modals/snapshot-create-modal";
import type { SnapshotLaunchTarget } from "@/components/modals/snapshot-launch-modal";

/** What a page can ask the dashboard to open. The modals themselves live in DialogHost. */
export interface Dialogs {
  openFreshLaunch(): void;
  openSnapshot(target: SnapshotTarget): void;
  openLaunchFromSnapshot(target: SnapshotLaunchTarget): void;
  openT3Links(sandbox: SandboxSummary): void;
  openSshConnections(sandbox: SandboxSummary): void;
  openSandboxContext(sandbox: SandboxSummary): void;
  openT3Favorites(sandbox: SandboxSummary): void;
  openHostT3Links(): void;
}

export const DialogsContext = createContext<Dialogs | null>(null);

export function useDialogs(): Dialogs {
  const dialogs = useContext(DialogsContext);
  if (!dialogs) throw new Error("useDialogs must be used within DialogHost");
  return dialogs;
}
