import { createModelFallback, type ModelFallback } from "./model-fallback";
import { windowBrowser, type BrowserPort } from "./browser";
import { createInventory, type Inventory, type InventoryState } from "./inventory";
import { createModalProfile, type ModalProfile, type ModalProfileState } from "./modal-profile";
import { createBuilder, type Builder, type BuilderState } from "./builder";
import { createFactorySettings, type FactorySettings, type FactorySettingsState } from "./factory-settings";
import { createConnections, type Connections, type ModalProfilesState } from "./connections";
import { createHostConfig, type HostConfig, type HostConfigState } from "./host-config";
import { createGithubConnection, type GithubConnection, type GithubConnectionState } from "./github-connection";
import { createToolsReport, type ToolsReport, type ToolsReportState } from "./tools-report";
import { createSettingsTransfer, type DownloadPort, type SettingsTransfer, type SettingsTransferState } from "./settings-transfer";
import { createDriveBackup, type DriveBackup, type DriveBackupState } from "./drive-backup";
import { createFeedback, type Feedback, type FeedbackState } from "./feedback";
import { createRoute, type Route } from "./route";
import { IssueEditor } from "@/lib/issue-editor";
import { createOpenIssues, type OpenIssues, type OpenIssuesRequest, type OpenIssuesState } from "./open-issues";
import { createScratchpadNotes, type ScratchpadNotes, type ScratchpadNotesState } from "./scratchpad-notes";
import { createT3Connect, type T3Connect, type T3ConnectState } from "./t3-connect";
import { createAutomations, type Automations, type AutomationState } from "./automations";
import { createSignInAccounts, type SignInAccounts, type SignInAccountsState } from "./sign-in-accounts";
import { createAutomationInbox, type AutomationInbox, type AutomationInboxState } from "./automation-inbox";
import { createDecisions, type Decisions, type DecisionsState } from "./decisions";
import { createAutomationGraph, type AutomationGraph, type AutomationGraphState } from "./automation-dependency-graph";
import { createIssueWorkspace, type IssueWorkspace, type IssueWorkspaceState } from "./issue-workspace";

export type { BrowserPort } from "./browser";

/**
 * The dashboard's domain modules, wired to each other. The React layer creates one of these per
 * page load, calls `start()` once mounted, and hands each module to its pages through a hook.
 */
export interface Dashboard {
  feedback: Feedback;
  route: Route;
  modalProfile: ModalProfile;
  inventory: Inventory;
  builder: Builder;
  issueEditor: IssueEditor;
  t3Connect: T3Connect;
  modelFallback: ModelFallback;
  factorySettings: FactorySettings;
  /** Host Configuration: git identity, timezone, tunnel domain, SSH public key; also feeds the Setup Checklist. */
  hostConfig: HostConfig;
  /** The per-Factory GitHub Organization Connection (App Manifest flow, verification, runtime access). */
  githubConnection: GithubConnection;
  /** Stored Modal Profiles (the Connections section); also feeds the Setup Checklist. */
  connections: Connections;
  /** The Local Factory's startup tool report; feeds the Setup Checklist. */
  toolsReport: ToolsReport;
  /** Settings Export and import (ADR 0132). */
  settingsTransfer: SettingsTransfer;
  /** One shared Google Drive connection, usage backups, and reviewed restore (ADR 0172). */
  driveBackup: DriveBackup;
  scratchpadNotes: ScratchpadNotes;
  openIssues: OpenIssues;
  automations: Automations;
  automationInbox: AutomationInbox;
  automationGraph: AutomationGraph;
  issueWorkspace: IssueWorkspace;
  signInAccounts: SignInAccounts;
  decisions: Decisions;
  /** Begin route-scoped behaviour and first-load fetching. Returns a function that stops it. */
  start(): () => void;
}

export interface DashboardOptions {
  /** The route the page was opened on. */
  path?: string;
  browser?: BrowserPort;
  /** The Scratchpad Issue Draft editor; tests pass one with a fake request. */
  issueEditor?: IssueEditor;
  /** Fetches a page of open issues; tests pass a fake. */
  openIssuesRequest?: OpenIssuesRequest;
  /** The browser's IANA timezone, proposed until one is saved; tests pass a fake. */
  timezone?: () => string | null;
  /** Saves an exported file for the operator; tests pass a fake. */
  download?: DownloadPort;
  /** Seed module state, for server rendering and tests. */
  initial?: {
    feedback?: Partial<FeedbackState>;
    modalProfile?: Partial<ModalProfileState>;
    inventory?: Partial<InventoryState>;
    builder?: Partial<BuilderState>;
    t3Connect?: Partial<T3ConnectState>;
    factorySettings?: Partial<FactorySettingsState>;
    hostConfig?: Partial<HostConfigState>;
    githubConnection?: Partial<GithubConnectionState>;
    connections?: Partial<ModalProfilesState>;
    toolsReport?: Partial<ToolsReportState>;
    settingsTransfer?: Partial<SettingsTransferState>;
    driveBackup?: Partial<DriveBackupState>;
    scratchpadNotes?: Partial<ScratchpadNotesState>;
    openIssues?: Partial<OpenIssuesState>;
    automations?: Partial<AutomationState>;
    automationInbox?: Partial<AutomationInboxState>;
    automationGraph?: Partial<AutomationGraphState>;
    issueWorkspace?: Partial<IssueWorkspaceState>;
    signInAccounts?: Partial<SignInAccountsState>;
    decisions?: Partial<DecisionsState>;
  };
}

export function createDashboard({
  path = "/",
  browser = windowBrowser,
  issueEditor = new IssueEditor(),
  openIssuesRequest,
  timezone,
  download,
  initial = {},
}: DashboardOptions = {}): Dashboard {
  const feedback = createFeedback(initial.feedback);
  const route = createRoute(path);
  const modalProfile = createModalProfile({ storage: browser.storage }, initial.modalProfile);
  const inventory = createInventory(
    {
      profile: modalProfile,
      route,
      notify: feedback.notify,
      confirm: feedback.confirm,
      openTab: browser.openTab,
    },
    initial.inventory,
  );
  const modelFallback = createModelFallback(() => inventory.reloadSilently());
  const t3Connect = createT3Connect({ route, notify: feedback.notify, confirm: feedback.confirm }, initial.t3Connect);
  const factorySettings = createFactorySettings({ notify: feedback.notify }, initial.factorySettings);
  const hostConfig = createHostConfig({ notify: feedback.notify, timezone }, initial.hostConfig);
  const githubConnection = createGithubConnection(
    { notify: feedback.notify, confirm: feedback.confirm },
    initial.githubConnection,
  );
  const connections = createConnections(
    { notify: feedback.notify, confirm: feedback.confirm, reloadSelector: modalProfile.load },
    initial.connections,
  );
  const toolsReport = createToolsReport(initial.toolsReport);
  const settingsTransfer = createSettingsTransfer({ notify: feedback.notify, download }, initial.settingsTransfer);
  const driveBackup = createDriveBackup(
    { notify: feedback.notify, confirm: feedback.confirm },
    initial.driveBackup,
  );
  const builder = createBuilder(
    {
      inventory,
      profile: modalProfile,
      defaultRepository: factorySettings,
      notify: feedback.notify,
      confirm: feedback.confirm,
      browser,
    },
    initial.builder,
  );
  const scratchpadNotes = createScratchpadNotes(
    { notify: feedback.notify, confirm: feedback.confirm },
    initial.scratchpadNotes,
  );
  const openIssues = createOpenIssues(
    { request: openIssuesRequest, builder, settings: factorySettings, notify: feedback.notify },
    initial.openIssues,
  );
  const automations = createAutomations({ route, notify: feedback.notify }, initial.automations);
  const automationInbox = createAutomationInbox({ runs: automations }, initial.automationInbox);
  const automationGraph = createAutomationGraph({}, initial.automationGraph);
  const issueWorkspace = createIssueWorkspace({}, initial.issueWorkspace);
  const signInAccounts = createSignInAccounts({}, initial.signInAccounts);
  const decisions = createDecisions({ notify: feedback.notify }, initial.decisions);

  let bootstrapped = false;

  /**
   * First load, in this order: restore the remembered Modal Profile (before anything asks for
   * profile-scoped data), load profiles, models, Factory Settings with the Repository Catalog
   * and the Scratchpad catalog together, start the Builder on the Default Repository, load
   * Inventory, and finally follow a Launch Request named by `?launch=`. Host Configuration loads
   * alongside, but nothing waits for it: the Setup Checklist it feeds never holds the dashboard back.
   */
  async function bootstrap() {
    void hostConfig.load();
    void githubConnection.load();
    void connections.load();
    void toolsReport.load();
    void decisions.load(true);
    void driveBackup.load();
    await Promise.all([
      modalProfile.load(),
      builder.loadModels(),
      factorySettings.load(),
      scratchpadNotes.load(),
    ]);
    builder.preselectDefaultRepository();
    await Promise.all([inventory.reload(), inventory.loadFactoryCommitStatus()]);
    const pendingLaunch = browser.pendingLaunchId();
    if (pendingLaunch) await builder.track(pendingLaunch);
  }

  return {
    feedback,
    route,
    modalProfile,
    inventory,
    builder,
    issueEditor,
    t3Connect,
    modelFallback,
    factorySettings,
    hostConfig,
    githubConnection,
    connections,
    toolsReport,
    settingsTransfer,
    driveBackup,
    scratchpadNotes,
    openIssues,
    automations,
    automationInbox,
    automationGraph,
    issueWorkspace,
    signInAccounts,
    decisions,
    start() {
      const stopInventory = inventory.start();
      const stopBuilder = builder.start();
      const stopT3Connect = t3Connect.start();
      const stopAutomations = automations.start();
      const stopUnloadGuard = browser.guardUnload(() => issueEditor.dirty);
      if (!bootstrapped) {
        bootstrapped = true;
        void bootstrap();
      }
      return () => {
        stopInventory();
        stopBuilder();
        stopT3Connect();
        stopAutomations();
        issueEditor.dispose();
        stopUnloadGuard();
      };
    },
  };
}

export { windowBrowser };
