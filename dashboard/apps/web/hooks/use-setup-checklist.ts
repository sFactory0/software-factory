import { useMemo } from "react";
import { blockedEntries, evaluateChecklist, type ChecklistEntry } from "@/lib/dashboard/setup-checklist";
import { useConnections, useGithubConnection, useHostConfig, useToolsReport } from "./use-dashboard";

/** The Setup Checklist items still missing, from the modules whose state the rules read. */
export function useSetupChecklist(): ChecklistEntry[] {
  const hostConfig = useHostConfig();
  const modalProfiles = useConnections();
  const toolsReport = useToolsReport();
  const githubConnection = useGithubConnection();
  const { settings, credentials, status } = hostConfig;
  const { tools, available, status: toolsStatus } = toolsReport;
  const { profiles, defaultName, status: modalStatus } = modalProfiles;
  const githubStatus = githubConnection.status;
  const githubView = githubConnection.view;
  return useMemo(
    () =>
      evaluateChecklist({
        hostConfig: { settings, credentials, status },
        modalProfiles: { profiles, defaultName, status: modalStatus },
        toolsReport: { tools, available, status: toolsStatus },
        githubConnection: { status: githubStatus, view: githubView },
      }),
    [settings, credentials, status, profiles, defaultName, modalStatus, tools, available, toolsStatus, githubStatus, githubView],
  );
}

/** The missing checklist items that block a feature, with their fix messages and actions. */
export function useBlockedEntries(featureId: string): ChecklistEntry[] {
  const entries = useSetupChecklist();
  return useMemo(() => blockedEntries(entries, featureId), [entries, featureId]);
}

/** Why a feature is limited right now (an actionable message naming where to fix it), or null. */
export function useBlockedReason(featureId: string): string | null {
  const blockers = useBlockedEntries(featureId);
  return blockers.length ? blockers.map((entry) => entry.message).join(" ") : null;
}
