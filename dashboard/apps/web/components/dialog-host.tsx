"use client";

import { useMemo, useState, type ReactNode } from "react";
import { useRouter } from "next/navigation";
import { launchRepositoryName, type LaunchResponse, type SandboxSummary } from "@dashboard/types";
import { FreshSandboxModal } from "@/components/modals/fresh-sandbox-modal";
import { LaunchResultModal } from "@/components/modals/launch-result-modal";
import { SnapshotCreateModal, type SnapshotTarget } from "@/components/modals/snapshot-create-modal";
import { SnapshotLaunchModal, type SnapshotLaunchTarget } from "@/components/modals/snapshot-launch-modal";
import { HostT3LinksModal } from "@/components/modals/host-t3-links-modal";
import { SandboxContextModal } from "@/components/modals/sandbox-context-modal";
import { T3FavoritesModal } from "@/components/modals/t3-favorites-modal";
import { T3LinksModal } from "@/components/modals/t3-links-modal";
import { SshConnectionsModal } from "@/components/modals/ssh-connections-modal";
import {
  useDashboardModules,
  useFactorySettings,
  useModalProfile,
  useNotify,
  useT3Connect,
} from "@/hooks/use-dashboard";
import { DialogsContext, type Dialogs } from "@/hooks/use-dialogs";

/**
 * Owns which dialog is open and renders them. Pages ask for a dialog with `useDialogs()`; each
 * dialog gets what it shows from the domain modules, so nothing is threaded through pages.
 */
export function DialogHost({ children }: { children: ReactNode }) {
  const router = useRouter();
  const notify = useNotify();
  const { inventory } = useDashboardModules();
  const { profiles, selected: selectedProfile } = useModalProfile();
  const settings = useFactorySettings();
  const t3 = useT3Connect();

  const [freshOpen, setFreshOpen] = useState(false);
  const [snapshotTarget, setSnapshotTarget] = useState<SnapshotTarget | null>(null);
  const [launchSnapshotTarget, setLaunchSnapshotTarget] = useState<SnapshotLaunchTarget | null>(null);
  const [t3LinksTarget, setT3LinksTarget] = useState<SandboxSummary | null>(null);
  const [sshConnectionsTarget, setSshConnectionsTarget] = useState<SandboxSummary | null>(null);
  const [sandboxContextTarget, setSandboxContextTarget] = useState<SandboxSummary | null>(null);
  const [t3FavoritesTarget, setT3FavoritesTarget] = useState<SandboxSummary | null>(null);
  const [hostT3LinksOpen, setHostT3LinksOpen] = useState(false);
  const [result, setResult] = useState<{ result: LaunchResponse | null; logs: string[] }>({
    result: null,
    logs: [],
  });

  const dialogs = useMemo<Dialogs>(
    () => ({
      openFreshLaunch: () => setFreshOpen(true),
      openSnapshot: (target) => setSnapshotTarget(target),
      openLaunchFromSnapshot: (target) => {
        const known = inventory
          .snapshot()
          .snapshots.find((snap) => snap.image_id === target.image_id);
        setLaunchSnapshotTarget({
          ...target,
          launch_config: target.launch_config ?? known?.launch_config ?? null,
          restorable: target.restorable ?? known?.restorable,
        });
      },
      openT3Links: (sandbox) => setT3LinksTarget(sandbox),
      openSshConnections: (sandbox) => setSshConnectionsTarget(sandbox),
      openSandboxContext: (sandbox) => setSandboxContextTarget(sandbox),
      openT3Favorites: (sandbox) => setT3FavoritesTarget(sandbox),
      openHostT3Links: () => setHostT3LinksOpen(true),
    }),
    [inventory],
  );

  return (
    <DialogsContext.Provider value={dialogs}>
      {children}

      <FreshSandboxModal
        open={freshOpen}
        profiles={profiles}
        selectedProfile={selectedProfile}
        t3Connect={t3.view}
        defaultRepository={launchRepositoryName(
          settings.settings?.default_repository,
          settings.settings?.org,
        )}
        onClose={() => setFreshOpen(false)}
        onToast={notify}
        onLaunched={(launched, logs) => {
          setFreshOpen(false);
          setResult({ result: launched, logs });
        }}
      />

      <SnapshotCreateModal
        target={snapshotTarget}
        onClose={() => setSnapshotTarget(null)}
        onToast={notify}
        onCaptured={() => inventory.reload()}
      />

      <SnapshotLaunchModal
        target={launchSnapshotTarget}
        profiles={profiles}
        selectedProfile={selectedProfile}
        onClose={() => setLaunchSnapshotTarget(null)}
        onToast={notify}
        onLaunched={(launched) => {
          setLaunchSnapshotTarget(null);
          setResult({ result: launched, logs: [] });
        }}
      />

      <LaunchResultModal
        result={result.result}
        logs={result.logs}
        onClose={() => setResult({ result: null, logs: [] })}
        onViewSandboxes={() => {
          setResult({ result: null, logs: [] });
          router.push("/sandboxes");
          void inventory.reload();
        }}
        onToast={notify}
      />

      <HostT3LinksModal
        open={hostT3LinksOpen}
        onClose={() => setHostT3LinksOpen(false)}
        onToast={notify}
      />

      <SandboxContextModal
        target={sandboxContextTarget}
        onClose={() => setSandboxContextTarget(null)}
        onToast={notify}
      />

      <T3FavoritesModal
        target={t3FavoritesTarget}
        onClose={() => setT3FavoritesTarget(null)}
        onToast={notify}
      />

      <T3LinksModal
        target={t3LinksTarget}
        t3Connect={t3.view}
        t3ConnectFetchError={t3.fetchError}
        t3ConnectBusy={t3.busy}
        t3ConnectBusyLinks={t3.busyLinks}
        onLogin={t3.startLogin}
        onCancelLogin={t3.cancelLogin}
        onDisconnect={t3.disconnect}
        onSetConnected={(sandboxId, enabled, profile) => void t3.setSandboxLink(sandboxId, enabled, profile)}
        onClose={() => setT3LinksTarget(null)}
        onToast={notify}
        onLinkGenerated={(sandboxId, url) => {
          inventory.recordPairUrl(sandboxId, url);
          setT3LinksTarget((prev) => (prev && prev.id === sandboxId ? { ...prev, t3_pair_url: url } : prev));
        }}
      />

      <SshConnectionsModal
        target={sshConnectionsTarget}
        onClose={() => setSshConnectionsTarget(null)}
        onToast={notify}
      />
    </DialogsContext.Provider>
  );
}
