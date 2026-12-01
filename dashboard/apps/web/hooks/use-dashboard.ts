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

/** Ask the operator to confirm. Stable; never re-renders the caller. */
export const useConfirm = () => useDashboardModules().feedback.confirm;

/** The pending toast and confirmation, for the viewport that renders them. */
export const useFeedback = () => useModule(useDashboardModules().feedback);

/** The T3 Connect Account status and per-sandbox links, with their actions. */
export const useT3Connect = () => useModule(useDashboardModules().t3Connect);

/** Factory Settings and the Repository Catalog, with save, apply and refresh actions. */
export const useFactorySettings = () => useModule(useDashboardModules().factorySettings);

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
