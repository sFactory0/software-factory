import { createContext, useContext } from "react";
import type { Dashboard } from "@/lib/dashboard";
import { useModule } from "./use-module";

export const DashboardContext = createContext<Dashboard | null>(null);

/** The wired dashboard modules. Prefer the per-module hooks below. */
export function useDashboardModules(): Dashboard {
  const dashboard = useContext(DashboardContext);
  if (!dashboard) throw new Error("Dashboard hooks must be used within DashboardHost");
  return dashboard;
}

/** Report to the operator. Stable; never re-renders the caller. */
export const useNotify = () => useDashboardModules().feedback.notify;

/** The pending toast and confirmation, for the viewport that renders them. */
export const useFeedback = () => useModule(useDashboardModules().feedback);

/** The T3 Connect Account status and per-sandbox links, with their actions. */
export const useT3Connect = () => useModule(useDashboardModules().t3Connect);

/** Factory Settings and the Repository Catalog, with save, apply and refresh actions. */
export const useFactorySettings = () => useModule(useDashboardModules().factorySettings);

/** Host Configuration (git identity, timezone, tunnel domain, SSH public key), with save and remove actions. */
export const useHostConfig = () => useModule(useDashboardModules().hostConfig);

/** The GitHub Organization Connection card's state and actions. */
export const useGithubConnection = () => useModule(useDashboardModules().githubConnection);

/** The stored Modal Profiles of Connections, with add, replace token, default and remove actions. */
export const useConnections = () => useModule(useDashboardModules().connections);

/** The Local Factory's startup tool report, for the Setup Checklist. */
export const useToolsReport = () => useModule(useDashboardModules().toolsReport);

/** Settings Export and import: export download, file preview, section selection and apply. */
export const useSettingsTransfer = () => useModule(useDashboardModules().settingsTransfer);

/** The shared Google Drive connection, manual backup, and reviewed T3 usage restore. */
export const useDriveBackup = () => useModule(useDashboardModules().driveBackup);

/** Open GitHub issues listed in the Scratchpad, their selection, and the Builder handoff. */
export const useOpenIssues = () => useModule(useDashboardModules().openIssues);

/** Raw Notes in the Scratchpad: catalog, selection, draft and their actions. */
export const useScratchpadNotes = () => useModule(useDashboardModules().scratchpadNotes);

/** The selected Modal Profile and the profile list. */
export const useModalProfile = () => useModule(useDashboardModules().modalProfile);

/** Builder Workspaces, Prime Sandboxes, Development Sandboxes, Filesystem Snapshots and costs. */
export const useInventory = () => useModule(useDashboardModules().inventory);

/** The Builder: the launch draft, models, and the Launch Requests it starts and follows. */
export const useBuilder = () => useModule(useDashboardModules().builder);

/** The Scratchpad Issue Draft editor (a module with its own snapshot/subscribe). */
export const useIssueEditor = () => useDashboardModules().issueEditor;

/** Durable Factory Host automation tasks and runs, including saved Provider choices. */
export const useAutomations = () => useModule(useDashboardModules().automations);

/** Explicitly fetched GitHub issue inbox and per-repository execution settings. */
export const useAutomationInbox = () => useModule(useDashboardModules().automationInbox);

/** The retained per-repository issue dependency graph and its manual refresh. */
export const useAutomationGraph = () => useModule(useDashboardModules().automationGraph);

/** Direct, manually refreshed GitHub Issue detail and dependency context. */
export const useIssueWorkspace = () => useModule(useDashboardModules().issueWorkspace);

/** Every Provider Account card and Sign-in, with the actions that change them. */
export const useSignInAccounts = () => useModule(useDashboardModules().signInAccounts);

/** Saved fallback rules and enrolled conversation recovery. */
export const useModelFallback = () => useModule(useDashboardModules().modelFallback);

/** Durable operator decisions in the Factory State Store (`factory.db`). */
export const useDecisions = () => useModule(useDashboardModules().decisions);
