import { windowBrowser, type BrowserPort } from "./browser";
import { createInventory, type Inventory, type InventoryState } from "./inventory";
import { createModalProfile, type ModalProfile, type ModalProfileState } from "./modal-profile";
import { createBuilder, type Builder, type BuilderState } from "./builder";
import { createFactorySettings, type FactorySettings, type FactorySettingsState } from "./factory-settings";
import { createFeedback, type Feedback, type FeedbackState } from "./feedback";
import { createRoute, type Route } from "./route";
import { IssueEditor } from "@/lib/issue-editor";
import { createOpenIssues, type OpenIssues, type OpenIssuesRequest, type OpenIssuesState } from "./open-issues";
import { createScratchpadNotes, type ScratchpadNotes, type ScratchpadNotesState } from "./scratchpad-notes";
import { createT3Connect, type T3Connect, type T3ConnectState } from "./t3-connect";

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
  factorySettings: FactorySettings;
  scratchpadNotes: ScratchpadNotes;
  openIssues: OpenIssues;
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
  /** Seed module state, for server rendering and tests. */
  initial?: {
    feedback?: Partial<FeedbackState>;
    modalProfile?: Partial<ModalProfileState>;
    inventory?: Partial<InventoryState>;
    builder?: Partial<BuilderState>;
    t3Connect?: Partial<T3ConnectState>;
    factorySettings?: Partial<FactorySettingsState>;
    scratchpadNotes?: Partial<ScratchpadNotesState>;
    openIssues?: Partial<OpenIssuesState>;
  };
}

export function createDashboard({
  path = "/",
  browser = windowBrowser,
  issueEditor = new IssueEditor(),
  openIssuesRequest,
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
      navigate: browser.navigate,
    },
    initial.inventory,
  );
  const t3Connect = createT3Connect({ route, notify: feedback.notify }, initial.t3Connect);
  const factorySettings = createFactorySettings({ notify: feedback.notify }, initial.factorySettings);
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

  let bootstrapped = false;

  /**
   * First load, in this order: restore the remembered Modal Profile (before anything asks for
   * profile-scoped data), load profiles, models, Factory Settings with the Repository Catalog
   * and the Scratchpad catalog together, start the Builder on the Default Repository, load
   * Inventory, and finally follow a Launch Request named by `?launch=`.
   */
  async function bootstrap() {
    await Promise.all([
      modalProfile.load(),
      builder.loadModels(),
      factorySettings.load(),
      scratchpadNotes.load(),
    ]);
    builder.preselectDefaultRepository();
    await inventory.reload();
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
    factorySettings,
    scratchpadNotes,
    openIssues,
    start() {
      const stopInventory = inventory.start();
      const stopBuilder = builder.start();
      const stopT3Connect = t3Connect.start();
      const stopUnloadGuard = browser.guardUnload(() => issueEditor.dirty);
      if (!bootstrapped) {
        bootstrapped = true;
        void bootstrap();
      }
      return () => {
        stopInventory();
        stopBuilder();
        stopT3Connect();
        issueEditor.dispose();
        stopUnloadGuard();
      };
    },
  };
}

export { windowBrowser };
