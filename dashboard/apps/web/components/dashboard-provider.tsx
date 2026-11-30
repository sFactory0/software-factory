"use client";

import {
  createContext,
  useCallback,
  useContext,
  useEffect,
  useMemo,
  useRef,
  useState,
  type ReactNode,
} from "react";
import { usePathname, useRouter } from "next/navigation";
import type {
  AppTemplateKind,
  FactoryAppView,
  HealthCheckResponse,
  LaunchResponse,
  LaunchStatusResponse,
  ModelChoice,
  PrimeSandboxView,
  ProfileInfo,
  RepositoryCatalogCache,
  SandboxCost,
  SandboxCostsResponse,
  SandboxSummary,
  FactorySettingsView,
  ScratchpadCatalogResponse,
  ScratchpadNoteDetailView,
  ScratchpadSection,
  SnapshotSummary,
  VersionInfo,
} from "@dashboard/types";
import { ConfirmDialog, type ConfirmOptions } from "@/components/confirm-dialog";
import { FreshSandboxModal } from "@/components/modals/fresh-sandbox-modal";
import { LaunchResultModal } from "@/components/modals/launch-result-modal";
import {
  SnapshotCreateModal,
  type SnapshotTarget,
} from "@/components/modals/snapshot-create-modal";
import {
  SnapshotLaunchModal,
  type SnapshotLaunchTarget,
} from "@/components/modals/snapshot-launch-modal";
import { T3LinksModal } from "@/components/modals/t3-links-modal";
import { ToastViewport, type ToastKind, type ToastMessage } from "@/components/toast";
import { useLaunchObserver } from "@/hooks/use-launch-observer";
import { extractApiError } from "@/lib/format";
import { IssueEditor } from "@/lib/issue-editor";
import { defaultRepoSelection } from "@/lib/default-repository";
import { launchRepositoryName } from "@dashboard/types";
import { EMPTY_T3_CONNECT, requestT3Connect, safeT3ConnectMessage, t3ConnectNeedsPolling, t3ConnectSandboxPath, type T3ConnectLink, type T3ConnectView } from "@/lib/t3-connect";

export interface BuilderDraftState {
  prompt: string;
  name: string;
  repo: string | null;
  branch: string;
  template: AppTemplateKind;
  web_app: boolean;
  mobile_app: boolean;
  vm: boolean;
  memory: number | null;
  testing: boolean;
  full_clone: boolean;
  t3: boolean;
  no_t3_persist: boolean;
  t3_usage_volume: string;
  t3_port: number;
  t3_ssh_host: string;
  metro_port: number;
  modal: boolean;
  sops: boolean;
  browser: boolean;
  react_native: boolean;
  no_cloudflare: boolean;
  xfce: boolean;
  xfce_port: number;
  xfce_password: string;
  profile: string;
  provider: string;
  model: string;
  thought_level: string;
}

const MODAL_PROFILE_STORAGE_KEY = "sf-dashboard:modal-profile";

const DEFAULT_MODEL: ModelChoice = {
  provider: "antigravity",
  model: "gemini-4-hydrogen",
  label: "Antigravity · Gemini 4 Hydrogen",
  is_default: true,
  thought_levels: [
    { id: "low", label: "Low" },
    { id: "medium", label: "Medium" },
    { id: "high", label: "High" },
    { id: "xhigh", label: "Extra" },
  ],
  default_thought_level: "xhigh",
};

interface DashboardContextValue {
  loading: boolean;
  autoRefresh: boolean;
  setAutoRefresh: (value: boolean) => void;
  searchQuery: string;
  setSearchQuery: (value: string) => void;
  selectedProfile: string;
  selectProfile: (profile: string) => void;
  profiles: ProfileInfo[];
  profilesLoaded: boolean;
  version: VersionInfo | null;
  dashboardCommit: string | null;

  apps: FactoryAppView[];
  appsRefreshing: boolean;
  primes: PrimeSandboxView[];
  primesRefreshing: boolean;
  models: ModelChoice[];
  repoCatalog: RepositoryCatalogCache;
  repoRefreshing: boolean;
  sandboxes: SandboxSummary[];
  sandboxesRefreshing: boolean;
  sandboxCosts: Record<string, SandboxCost>;
  costsLoading: boolean;
  costsFetchedAt: string | null;
  snapshots: SnapshotSummary[];
  snapshotsRefreshing: boolean;

  builderDraft: BuilderDraftState;
  setBuilderDraft: React.Dispatch<React.SetStateAction<BuilderDraftState>>;
  builderSubmitting: boolean;
  activeLaunch: LaunchStatusResponse | null;
  trackLaunch: (requestId: string) => Promise<void>;
  dismissActiveLaunch: () => void;

  scratchpadCatalog: ScratchpadCatalogResponse;
  scratchpadLoaded: boolean;
  issueEditor: IssueEditor;
  scratchpadLoading: boolean;
  selectedNotes: Record<ScratchpadSection, ScratchpadNoteDetailView | null>;
  setSelectedNotes: React.Dispatch<
    React.SetStateAction<Record<ScratchpadSection, ScratchpadNoteDetailView | null>>
  >;
  factorySettings: FactorySettingsView | null;
  setFactorySettings: React.Dispatch<React.SetStateAction<FactorySettingsView | null>>;
  rawDraft: { title: string; content: string };
  setRawDraft: React.Dispatch<React.SetStateAction<{ title: string; content: string }>>;

  refreshAll: (silent?: boolean) => Promise<void>;
  refreshApps: () => Promise<void>;
  refreshPrimes: () => Promise<void>;
  refreshSandboxes: () => Promise<void>;
  refreshSnapshots: () => Promise<void>;
  refreshSandboxCosts: (force?: boolean) => Promise<void>;
  refreshGithubRepos: () => Promise<void>;
  fetchScratchpadNotes: () => Promise<void>;
  refreshScratchpadNotes: () => Promise<void>;
  selectScratchpadNote: (section: ScratchpadSection, filename: string) => Promise<void>;
  deleteScratchpadNote: (
    section: ScratchpadSection,
    filename: string,
    title?: string,
  ) => Promise<void>;
  loadNoteIntoBuilder: (note: ScratchpadNoteDetailView) => void;

  submitAppPrompt: () => Promise<void>;
  openFactoryApp: (app: FactoryAppView) => Promise<void>;
  relaunchFactoryApp: (
    app: { app_id: string },
    opts?: { resume?: boolean },
  ) => Promise<void>;
  deleteFactoryApp: (app: FactoryAppView) => Promise<void>;
  terminateSandbox: (sb: SandboxSummary) => Promise<void>;
  deleteSnapshotRecord: (snap: SnapshotSummary) => Promise<void>;

  openFreshLaunchModal: () => void;
  openSnapshotModal: (target: SnapshotTarget) => void;
  openLaunchFromSnapshotModal: (target: SnapshotLaunchTarget) => void;
  openT3LinksModal: (target: SandboxSummary) => void;
  showToast: (message: string, type?: ToastKind) => void;
  t3Connect: T3ConnectView;
  t3ConnectFetchError: string | null;
  t3ConnectBusy: boolean;
  t3ConnectBusyLinks: string[];
  refreshT3Connect: () => Promise<void>;
  startT3ConnectLogin: () => Promise<void>;
  cancelT3ConnectLogin: () => Promise<void>;
  disconnectT3Connect: () => Promise<void>;
  setSandboxT3Connect: (sandboxId: string, enabled: boolean, profile?: string | null) => Promise<void>;
}

const DashboardContext = createContext<DashboardContextValue | null>(null);

export function useDashboard(): DashboardContextValue {
  const ctx = useContext(DashboardContext);
  if (!ctx) {
    throw new Error("useDashboard must be used within DashboardProvider");
  }
  return ctx;
}

export function DashboardProvider({ children }: { children: ReactNode }) {
  const router = useRouter();
  const pathname = usePathname();
  const pathnameRef = useRef(pathname);
  useEffect(() => {
    pathnameRef.current = pathname;
  }, [pathname]);

  const [loading, setLoading] = useState(false);
  const [autoRefresh, setAutoRefresh] = useState(false);
  const [searchQuery, setSearchQuery] = useState("");
  const [selectedProfile, setSelectedProfile] = useState("all");
  const [profiles, setProfiles] = useState<ProfileInfo[]>([]);
  const [profilesLoaded, setProfilesLoaded] = useState(false);
  const [version, setVersion] = useState<VersionInfo | null>(null);
  const [dashboardCommit, setDashboardCommit] = useState<string | null>(null);

  const [apps, setApps] = useState<FactoryAppView[]>([]);
  const [appsRefreshing, setAppsRefreshing] = useState(false);
  const [primes, setPrimes] = useState<PrimeSandboxView[]>([]);
  const [primesRefreshing, setPrimesRefreshing] = useState(false);
  const [models, setModels] = useState<ModelChoice[]>([DEFAULT_MODEL]);
  const [repoCatalog, setRepoCatalog] = useState<RepositoryCatalogCache>({
    org: null,
    refreshed_at: null,
    repos: [],
  });
  const [repoRefreshing, setRepoRefreshing] = useState(false);
  const [issueEditor] = useState(() => new IssueEditor());
  useEffect(() => {
    const beforeUnload = (event: BeforeUnloadEvent) => { if (issueEditor.dirty) event.preventDefault(); };
    window.addEventListener("beforeunload", beforeUnload);
    return () => { issueEditor.dispose(); window.removeEventListener("beforeunload", beforeUnload); };
  }, [issueEditor]);
  const [sandboxes, setSandboxes] = useState<SandboxSummary[]>([]);
  const [t3Connect, setT3Connect] = useState<T3ConnectView>(EMPTY_T3_CONNECT);
  const [t3ConnectFetchError, setT3ConnectFetchError] = useState<string | null>(null);
  const [t3ConnectBusy, setT3ConnectBusy] = useState(false);
  const [t3ConnectBusyLinks, setT3ConnectBusyLinks] = useState<string[]>([]);
  const t3ConnectBusyLinksRef = useRef(new Set<string>());
  const t3ConnectActionBusyRef = useRef(false);
  const t3ConnectLinkGenerations = useRef(new Map<string, number>());
  const t3ConnectGeneration = useRef(0);
  const t3ConnectController = useRef<AbortController | null>(null);
  const [sandboxesRefreshing, setSandboxesRefreshing] = useState(false);
  const [sandboxCosts, setSandboxCosts] = useState<Record<string, SandboxCost>>({});
  const [costsLoading, setCostsLoading] = useState(false);
  const [costsFetchedAt, setCostsFetchedAt] = useState<string | null>(null);
  const [snapshots, setSnapshots] = useState<SnapshotSummary[]>([]);
  const [snapshotsRefreshing, setSnapshotsRefreshing] = useState(false);

  const [builderDraft, setBuilderDraft] = useState<BuilderDraftState>({
    prompt: "",
    name: "",
    repo: null,
    branch: "",
    template: "nextjs",
    web_app: true,
    mobile_app: false,
    vm: true,
    memory: 1,
    testing: false,
    full_clone: false,
    t3: true,
    no_t3_persist: false,
    t3_usage_volume: "t3code-usage-v1",
    t3_port: 3775,
    t3_ssh_host: "",
    metro_port: 8081,
    modal: true,
    sops: true,
    browser: false,
    react_native: false,
    no_cloudflare: true,
    xfce: false,
    xfce_port: 3000,
    xfce_password: "",
    profile: "",
    provider: "antigravity",
    model: "gemini-4-hydrogen",
    thought_level: "xhigh",
  });
  const [builderSubmitting, setBuilderSubmitting] = useState(false);
  const [activeLaunch, setActiveLaunch] = useState<LaunchStatusResponse | null>(null);

  const [scratchpadCatalog, setScratchpadCatalog] = useState<ScratchpadCatalogResponse>({
    config_repo: "",
    refreshed_at: null,
    raw_directory: "raw",
    raw: [],
  });
  const [scratchpadLoaded, setScratchpadLoaded] = useState(false);
  const [scratchpadLoading, setScratchpadLoading] = useState(false);
  const [selectedNotes, setSelectedNotes] = useState<
    Record<ScratchpadSection, ScratchpadNoteDetailView | null>
  >({ raw: null });
  const [factorySettings, setFactorySettings] = useState<FactorySettingsView | null>(null);
  const [rawDraft, setRawDraft] = useState({ title: "", content: "" });

  // Modals
  const [freshModalOpen, setFreshModalOpen] = useState(false);
  const [snapshotTarget, setSnapshotTarget] = useState<SnapshotTarget | null>(null);
  const [launchSnapshotTarget, setLaunchSnapshotTarget] = useState<SnapshotLaunchTarget | null>(
    null,
  );
  const [t3LinksTarget, setT3LinksTarget] = useState<SandboxSummary | null>(null);
  const [resultModalState, setResultModalState] = useState<{
    result: LaunchResponse | null;
    logs: string[];
  }>({ result: null, logs: [] });

  // Toast
  const [toast, setToast] = useState<ToastMessage | null>(null);
  const toastTimerRef = useRef<ReturnType<typeof setTimeout> | null>(null);
  const showToast = useCallback((message: string, type: ToastKind = "info") => {
    if (toastTimerRef.current) clearTimeout(toastTimerRef.current);
    const id = Date.now();
    setToast({ id, message, type });
    toastTimerRef.current = setTimeout(
      () => setToast((cur) => (cur?.id === id ? null : cur)),
      type === "error" ? 6000 : 3000,
    );
  }, []);

  // Confirm Dialog
  const [confirmState, setConfirmState] = useState<{
    options: ConfirmOptions;
    resolve: (accepted: boolean) => void;
  } | null>(null);

  const confirmAction = useCallback((options: ConfirmOptions): Promise<boolean> => {
    return new Promise((resolve) => {
      setConfirmState({ options, resolve });
    });
  }, []);

  const selectedProfileRef = useRef(selectedProfile);
  const lastCostFetchAtRef = useRef(0);
  const costRequestSeqRef = useRef(0);
  const refreshSeqRef = useRef(0);
  const refreshInFlightRef = useRef(false);
  const appsInFlightRef = useRef(false);
  const primesInFlightRef = useRef(false);
  const sandboxesInFlightRef = useRef(false);
  const snapshotsInFlightRef = useRef(false);
  useEffect(() => {
    selectedProfileRef.current = selectedProfile;
  }, [selectedProfile]);

  const buildProfileQueries = useCallback((profile?: string) => {
    const prof = profile ?? selectedProfileRef.current;
    const profileParam = prof ? `profile=${encodeURIComponent(prof)}` : "";
    const sbParams = ["all_apps=true"];
    if (profileParam) sbParams.push(profileParam);
    return {
      prof,
      sbQuery: `?${sbParams.join("&")}`,
      snapQuery: profileParam ? `?${profileParam}` : "",
    };
  }, []);

  const fetchSandboxCosts = useCallback(
    async ({ profile, force = false }: { profile?: string; force?: boolean } = {}) => {
      const prof = profile ?? selectedProfileRef.current;
      const seq = ++costRequestSeqRef.current;
      setCostsLoading(true);
      try {
        const params = new URLSearchParams({ all_apps: "true" });
        if (prof) params.set("profile", prof);
        if (force) params.set("refresh", "true");
        const res = await fetch(`/api/sandboxes/costs?${params.toString()}`, {
          cache: "no-store",
        });
        if (!res.ok || seq !== costRequestSeqRef.current) return;
        const data = (await res.json()) as SandboxCostsResponse;
        if (seq !== costRequestSeqRef.current) return;
        setSandboxCosts(data.costs ?? {});
        setCostsFetchedAt(data.fetched_at ?? null);
        lastCostFetchAtRef.current = Date.now();
      } catch (err) {
        console.error("Failed refreshing sandbox costs:", err);
      } finally {
        if (seq === costRequestSeqRef.current) {
          setCostsLoading(false);
        }
      }
    },
    [],
  );

  const refreshSandboxCosts = useCallback(
    async (force = true) => {
      await fetchSandboxCosts({ force });
    },
    [fetchSandboxCosts],
  );

  const fetchSlice = useCallback(
    async <T,>(url: string, apply: (data: T) => void, expectedSeq = refreshSeqRef.current) => {
      try {
        const res = await fetch(url, { cache: "no-store" });
        if (res.ok) {
          const data = (await res.json()) as T;
          if (expectedSeq === refreshSeqRef.current) apply(data);
        }
      } catch (err) {
        console.error(`Failed refreshing ${url}:`, err);
      }
    },
    [],
  );

  const refreshApps = useCallback(async () => {
    if (appsInFlightRef.current) return;
    appsInFlightRef.current = true;
    setAppsRefreshing(true);
    try {
      const { prof, snapQuery } = buildProfileQueries();
      await Promise.all([
        fetchSlice<FactoryAppView[]>(`/api/apps${snapQuery}`, setApps),
        fetchSandboxCosts({ profile: prof, force: false }),
      ]);
    } finally {
      appsInFlightRef.current = false;
      setAppsRefreshing(false);
    }
  }, [buildProfileQueries, fetchSandboxCosts, fetchSlice]);

  const refreshPrimes = useCallback(async () => {
    if (primesInFlightRef.current) return;
    primesInFlightRef.current = true;
    setPrimesRefreshing(true);
    try {
      const { prof, snapQuery } = buildProfileQueries();
      await Promise.all([
        fetchSlice<PrimeSandboxView[]>(`/api/primes${snapQuery}`, setPrimes),
        fetchSandboxCosts({ profile: prof, force: false }),
      ]);
    } finally {
      primesInFlightRef.current = false;
      setPrimesRefreshing(false);
    }
  }, [buildProfileQueries, fetchSandboxCosts, fetchSlice]);

  const refreshSandboxes = useCallback(async () => {
    if (sandboxesInFlightRef.current) return;
    sandboxesInFlightRef.current = true;
    setSandboxesRefreshing(true);
    try {
      const { sbQuery } = buildProfileQueries();
      await fetchSlice<SandboxSummary[]>(`/api/sandboxes${sbQuery}`, setSandboxes);
    } finally {
      sandboxesInFlightRef.current = false;
      setSandboxesRefreshing(false);
    }
  }, [buildProfileQueries, fetchSlice]);

  const refreshSnapshots = useCallback(async () => {
    if (snapshotsInFlightRef.current) return;
    snapshotsInFlightRef.current = true;
    setSnapshotsRefreshing(true);
    try {
      const { snapQuery } = buildProfileQueries();
      await fetchSlice<SnapshotSummary[]>(`/api/snapshots${snapQuery}`, setSnapshots);
    } finally {
      snapshotsInFlightRef.current = false;
      setSnapshotsRefreshing(false);
    }
  }, [buildProfileQueries, fetchSlice]);

  const refreshAll = useCallback(async (silent = false, profileOverride?: string) => {
    if (silent && refreshInFlightRef.current) return;
    const seq = ++refreshSeqRef.current;
    refreshInFlightRef.current = true;
    if (!silent) setLoading(true);
    const { prof, sbQuery, snapQuery } = buildProfileQueries(profileOverride);
    const nowMs = Date.now();
    const shouldFetchCosts =
      !silent || profileOverride !== undefined || nowMs - lastCostFetchAtRef.current >= 60_000;
    if (shouldFetchCosts) {
      void fetchSandboxCosts({
        profile: prof,
        force: false,
      });
    }

    const sbPromise = fetchSlice<SandboxSummary[]>(`/api/sandboxes${sbQuery}`, setSandboxes, seq);
    const snapPromise = fetchSlice<SnapshotSummary[]>(`/api/snapshots${snapQuery}`, setSnapshots, seq);
    const appsPromise = fetchSlice<FactoryAppView[]>(`/api/apps${snapQuery}`, setApps, seq);
    const primesPromise = fetchSlice<PrimeSandboxView[]>(`/api/primes${snapQuery}`, setPrimes, seq);

    const activePath = pathnameRef.current || "/";
    const primaryPromise = activePath.startsWith("/sandboxes")
      ? sbPromise
      : activePath.startsWith("/snapshots")
        ? snapPromise
        : Promise.all([sbPromise, snapPromise, appsPromise, primesPromise]);

    void Promise.allSettled([sbPromise, snapPromise, appsPromise, primesPromise]).finally(() => {
      if (seq === refreshSeqRef.current) {
        refreshInFlightRef.current = false;
      }
    });

    try {
      await primaryPromise;
    } finally {
      if (!silent && seq === refreshSeqRef.current) {
        setLoading(false);
      }
    }
  }, [buildProfileQueries, fetchSandboxCosts, fetchSlice]);

  const { track: trackLaunch, dismiss: dismissActiveLaunch } = useLaunchObserver({
    onStatus: setActiveLaunch,
    onRefresh: () => refreshAll(true),
  });

  const fetchScratchpadNotes = useCallback(async () => {
    try {
      const res = await fetch("/api/scratchpad/notes", { cache: "no-store" });
      if (!res.ok) {
        const err = await extractApiError(res);
        throw new Error(err.message);
      }
      const data = (await res.json()) as ScratchpadCatalogResponse;
      setScratchpadCatalog(data);
      setScratchpadLoaded(true);
    } catch (err) {
      console.error("Failed loading cached Scratchpad notes:", err);
    }
  }, []);

  const selectScratchpadNote = useCallback(
    async (section: ScratchpadSection, filename: string) => {
      if (!filename) return;
      try {
        const res = await fetch(
          `/api/scratchpad/notes/${encodeURIComponent(filename)}?section=${encodeURIComponent(section)}`,
          { cache: "no-store" },
        );
        if (!res.ok) {
          const err = await extractApiError(res);
          throw new Error(err.message);
        }
        const detail = (await res.json()) as ScratchpadNoteDetailView;
        setSelectedNotes((prev) => ({ ...prev, [section]: detail }));
      } catch (err) {
        showToast(
          `Failed loading note: ${err instanceof Error ? err.message : String(err)}`,
          "error",
        );
      }
    },
    [showToast],
  );

  const refreshScratchpadNotes = useCallback(async () => {
    if (scratchpadLoading) return;
    setScratchpadLoading(true);
    try {
      const res = await fetch("/api/scratchpad/notes/refresh", {
        method: "POST",
        cache: "no-store",
      });
      if (!res.ok) {
        const err = await extractApiError(res);
        throw new Error(err.message);
      }
      const data = (await res.json()) as ScratchpadCatalogResponse;
      setScratchpadCatalog(data);
      setScratchpadLoaded(true);

      for (const sec of ["raw"] as const) {
        const current = selectedNotes[sec];
        if (!current) continue;
        const match = (data.raw || []).find((item) => item.filename === current.filename);
        if (!match) {
          setSelectedNotes((prev) => ({ ...prev, [sec]: null }));
        } else if (match.sha !== current.sha) {
          await selectScratchpadNote(sec, current.filename);
        }
      }
      showToast(
        `Loaded ${(data.raw || []).length} Raw note(s).`,
      );
    } catch (err) {
      showToast(
        `Scratchpad refresh failed: ${err instanceof Error ? err.message : String(err)}`,
        "error",
      );
    } finally {
      setScratchpadLoading(false);
    }
  }, [scratchpadLoading, selectedNotes, selectScratchpadNote, showToast]);

  const refreshGithubRepos = useCallback(async () => {
    if (repoRefreshing) return;
    setRepoRefreshing(true);
    try {
      const res = await fetch("/api/github/repos/refresh", {
        method: "POST",
        cache: "no-store",
      });
      if (!res.ok) {
        const err = await extractApiError(res);
        throw new Error(err.message);
      }
      const data = (await res.json()) as RepositoryCatalogCache;
      setRepoCatalog(data);
      showToast(`Loaded ${(data.repos || []).length} repositories.`);
    } catch (err) {
      showToast(
        `Repo refresh failed: ${err instanceof Error ? err.message : String(err)}`,
        "error",
      );
    } finally {
      setRepoRefreshing(false);
    }
  }, [repoRefreshing, showToast]);

  // Initial hydration
  useEffect(() => {
    let loadedSettings: FactorySettingsView | null = null;
    let loadedCatalog: RepositoryCatalogCache | null = null;
    async function init() {
      if (typeof window !== "undefined") {
        try {
          const savedProfile = window.localStorage.getItem(MODAL_PROFILE_STORAGE_KEY)?.trim();
          if (savedProfile) {
            selectedProfileRef.current = savedProfile;
            setSelectedProfile(savedProfile);
          }
        } catch {
          // Ignore storage read errors
        }
      }

      await Promise.all([
        fetch("/api/profiles", { cache: "no-store" })
          .then((r) => (r.ok ? r.json() : []))
          .then((data: ProfileInfo[]) => {
            setProfiles(data);
            if (
              selectedProfileRef.current !== "all" &&
              data.length > 0 &&
              !data.some((p) => p.name === selectedProfileRef.current)
            ) {
              selectedProfileRef.current = "all";
              setSelectedProfile("all");
              try {
                window.localStorage.setItem(MODAL_PROFILE_STORAGE_KEY, "all");
              } catch {
                // Ignore storage write errors
              }
            }
          })
          .catch((e) => console.error("Failed fetching profiles:", e))
          .finally(() => setProfilesLoaded(true)),
        fetch("/api/version", { cache: "no-store" })
          .then((r) => (r.ok ? r.json() : null))
          .then((data: VersionInfo | null) => setVersion(data))
          .catch((e) => console.error("Failed fetching version:", e)),
        fetch("/api/health", { cache: "no-store" })
          .then((r) => (r.ok ? r.json() : null))
          .then((data: HealthCheckResponse | null) => {
            if (!data) return;
            setDashboardCommit(data.dashboard_commit ?? null);
          })
          .catch((e) => console.error("Failed fetching health:", e)),
        fetch("/api/models", { cache: "no-store" })
          .then((r) => (r.ok ? r.json() : []))
          .then((items: ModelChoice[]) => {
            if (Array.isArray(items) && items.length > 0) {
              setModels(items);
              const def = items.find((m) => m.is_default) ?? items[0];
              setBuilderDraft((prev) => ({
                ...prev,
                provider: def.provider,
                model: def.model,
                thought_level:
                  prev.provider === def.provider &&
                  prev.model === def.model &&
                  prev.thought_level
                    ? prev.thought_level
                    : (def.default_thought_level ?? ""),
              }));
            }
          })
          .catch((e) => console.error("Failed fetching models:", e)),
        fetch("/api/github/repos", { cache: "no-store" })
          .then((r) => (r.ok ? r.json() : null))
          .then((data: RepositoryCatalogCache | null) => {
            if (data) setRepoCatalog((loadedCatalog = data));
          })
          .catch((e) => console.error("Failed loading cached GitHub repos:", e)),
        fetch("/api/settings", { cache: "no-store" })
          .then((r) => (r.ok ? r.json() : null))
          .then((data: FactorySettingsView | null) => {
            if (data) setFactorySettings((loadedSettings = data));
          })
          .catch((e) => console.error("Failed loading Factory Settings:", e)),
        fetchScratchpadNotes(),
      ]);
      // The Builder starts on the Default Repository; deselecting it returns to new-app mode.
      const initialSelection = defaultRepoSelection(loadedSettings, loadedCatalog);
      if (initialSelection) {
        setBuilderDraft((prev) => (prev.repo ? prev : { ...prev, ...initialSelection }));
      }
      await refreshAll();

      if (typeof window !== "undefined") {
        const params = new URLSearchParams(window.location.search);
        const pendingLaunch = params.get("launch");
        if (pendingLaunch) {
          await trackLaunch(pendingLaunch);
        }
      }
    }
    void init();
  }, [fetchScratchpadNotes, refreshAll, trackLaunch]);

  // Hash-route compatibility redirect
  useEffect(() => {
    if (typeof window === "undefined") return;
    const hash = window.location.hash.replace(/^#/, "");
    const search = window.location.search;
    if (hash === "sandboxes" || hash === "snapshots" || hash === "scratchpad") {
      router.replace(`/${hash}${search}`);
    } else if (hash === "builder") {
      router.replace(`/${search}`);
    }
  }, [router]);

  // 5s Auto-Refresh timer (scoped to active route with overlap protection)
  useEffect(() => {
    if (!autoRefresh) return;
    const timer = setInterval(() => {
      const path = pathnameRef.current || "/";
      if (path === "/") {
        void refreshApps();
        void refreshPrimes();
      } else if (path.startsWith("/sandboxes")) {
        void refreshSandboxes();
        if (Date.now() - lastCostFetchAtRef.current >= 60_000) {
          void fetchSandboxCosts({ force: false });
        }
      } else if (path.startsWith("/snapshots")) {
        void refreshSnapshots();
      }
    }, 5000);
    return () => clearInterval(timer);
  }, [autoRefresh, fetchSandboxCosts, refreshApps, refreshPrimes, refreshSandboxes, refreshSnapshots]);

  const selectProfile = useCallback(
    (name: string) => {
      selectedProfileRef.current = name;
      setSelectedProfile(name);
      if (typeof window !== "undefined") {
        try {
          window.localStorage.setItem(MODAL_PROFILE_STORAGE_KEY, name);
        } catch {
          // Ignore storage write errors
        }
      }
      void refreshAll(false, name);
    },
    [refreshAll],
  );

  const submitAppPrompt = useCallback(async () => {
    const hasRepo = Boolean(builderDraft.repo && builderDraft.repo.trim());
    const hasPrompt = Boolean(builderDraft.prompt && builderDraft.prompt.trim());
    if ((!hasRepo && !hasPrompt) || builderSubmitting) return;

    setBuilderSubmitting(true);
    try {
      const effectiveVm = Boolean(builderDraft.vm || builderDraft.xfce);
      const effectiveMobile =
        !hasRepo && builderDraft.template === "nextjs" ? builderDraft.mobile_app : false;
      const effectiveReactNative = Boolean(builderDraft.react_native || effectiveMobile);
      const payload = {
        prompt: hasPrompt ? builderDraft.prompt.trim() : "",
        name: builderDraft.name.trim() || null,
        repo: hasRepo ? builderDraft.repo!.trim() : null,
        branch: hasRepo && builderDraft.branch.trim() ? builderDraft.branch.trim() : null,
        template: builderDraft.template,
        web_app: builderDraft.web_app,
        mobile_app: effectiveMobile,
        vm: effectiveVm,
        memory: effectiveVm ? builderDraft.memory : null,
        testing: builderDraft.testing,
        full_clone: builderDraft.full_clone,
        t3: builderDraft.t3,
        no_t3_persist: builderDraft.no_t3_persist,
        t3_usage_volume: builderDraft.t3_usage_volume.trim() || "t3code-usage-v1",
        t3_port: builderDraft.t3_port,
        t3_ssh_host: builderDraft.t3_ssh_host.trim() || null,
        metro_port: builderDraft.metro_port,
        modal: builderDraft.modal,
        sops: builderDraft.sops,
        browser: builderDraft.browser,
        react_native: effectiveReactNative,
        no_cloudflare: builderDraft.no_cloudflare,
        xfce: builderDraft.xfce,
        xfce_port: builderDraft.xfce_port,
        xfce_password: builderDraft.xfce_password.trim() || null,
        profile:
          builderDraft.profile || (selectedProfile !== "all" ? selectedProfile : null),
        provider: builderDraft.provider,
        model: builderDraft.model,
        thought_level: builderDraft.thought_level || null,
      };
      const res = await fetch("/api/apps", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify(payload),
      });
      if (!res.ok) {
        const err = await extractApiError(res);
        throw new Error(err.message);
      }
      const data = (await res.json()) as { request_id: string };
      const nextSelection = defaultRepoSelection(factorySettings, repoCatalog);
      setBuilderDraft((prev) => ({
        ...prev,
        prompt: "",
        name: "",
        repo: nextSelection?.repo ?? null,
        branch: nextSelection?.branch ?? "",
        web_app: prev.template === "nextjs",
      }));
      await refreshAll(true);
      await trackLaunch(data.request_id);
    } catch (err) {
      showToast(
        `Launch failed: ${err instanceof Error ? err.message : String(err)}`,
        "error",
      );
    } finally {
      setBuilderSubmitting(false);
    }
  }, [builderDraft, builderSubmitting, selectedProfile, refreshAll, trackLaunch, showToast, factorySettings, repoCatalog]);

  const openFactoryApp = useCallback(
    async (app: FactoryAppView) => {
      try {
        const res = await fetch(`/api/apps/${encodeURIComponent(app.app_id)}/open`, {
          method: "POST",
        });
        if (!res.ok) {
          const err = await extractApiError(res);
          if (res.status === 409 && err.code === "sandbox_stopped") {
            showToast("Sandbox stopped — use Relaunch or Resume Snapshot.", "error");
            await refreshAll(true);
            return;
          }
          throw new Error(err.message);
        }
        const data = (await res.json()) as { handoff_url: string };
        window.location.assign(data.handoff_url);
      } catch (err) {
        showToast(
          `Could not open T3 chat: ${err instanceof Error ? err.message : String(err)}`,
          "error",
        );
      }
    },
    [refreshAll, showToast],
  );

  const relaunchFactoryApp = useCallback(
    async (app: { app_id: string }, { resume = false }: { resume?: boolean } = {}) => {
      if (!app?.app_id) return;
      try {
        const suffix = resume ? "?resume=true" : "";
        const res = await fetch(
          `/api/apps/${encodeURIComponent(app.app_id)}/relaunch${suffix}`,
          { method: "POST" },
        );
        if (!res.ok) {
          const err = await extractApiError(res);
          throw new Error(err.message);
        }
        const data = (await res.json()) as { request_id: string };
        await refreshAll(true);
        await trackLaunch(data.request_id);
      } catch (err) {
        showToast(
          `Relaunch failed: ${err instanceof Error ? err.message : String(err)}`,
          "error",
        );
      }
    },
    [refreshAll, trackLaunch, showToast],
  );

  const deleteFactoryApp = useCallback(
    async (app: FactoryAppView) => {
      const message =
        app.runtime_status === "running"
          ? `Delete "${app.title}" and remove its workspace from the sandbox? (Sibling apps in the Prime Sandbox keep running.)`
          : `Delete "${app.title}" from Factory Apps?`;
      const accepted = await confirmAction({
        title: "Delete Factory App",
        message,
        confirmLabel: "Delete",
        destructive: true,
      });
      if (!accepted) return;

      try {
        const res = await fetch(`/api/apps/${encodeURIComponent(app.app_id)}`, {
          method: "DELETE",
        });
        if (!res.ok) {
          const err = await extractApiError(res);
          throw new Error(err.message);
        }
        showToast(`Deleted "${app.title}".`);
        await refreshAll();
      } catch (err) {
        showToast(
          `Delete failed: ${err instanceof Error ? err.message : String(err)}`,
          "error",
        );
      }
    },
    [confirmAction, refreshAll, showToast],
  );

  const terminateSandbox = useCallback(
    async (sb: SandboxSummary) => {
      const targetName = sb.name ? `${sb.name} (${sb.id})` : sb.id;
      const accepted = await confirmAction({
        title: "Terminate Sandbox",
        message: `Are you sure you want to terminate sandbox ${targetName}?`,
        confirmLabel: "Terminate",
        destructive: true,
      });
      if (!accepted) return;

      try {
        const profileParam = sb.profile
          ? `?profile=${encodeURIComponent(sb.profile)}`
          : "";
        const res = await fetch(
          `/api/sandboxes/${encodeURIComponent(sb.id)}/terminate${profileParam}`,
          { method: "POST" },
        );
        if (!res.ok) {
          const err = await extractApiError(res, "Termination failed");
          throw new Error(err.message);
        }
        showToast(`Sandbox ${sb.id} terminated.`);
        setSandboxCosts((prev) => {
          if (!(sb.id in prev)) return prev;
          const next = { ...prev };
          delete next[sb.id];
          return next;
        });
        await refreshAll();
      } catch (err) {
        showToast(
          `Error terminating sandbox: ${err instanceof Error ? err.message : String(err)}`,
          "error",
        );
      }
    },
    [confirmAction, refreshAll, showToast],
  );

  const deleteSnapshotRecord = useCallback(
    async (snap: SnapshotSummary) => {
      const accepted = await confirmAction({
        title: "Remove Snapshot Record",
        message: `Remove snapshot record ${snap.image_id} from the registry?`,
        confirmLabel: "Remove",
        destructive: true,
      });
      if (!accepted) return;

      try {
        const res = await fetch(`/api/snapshots/${encodeURIComponent(snap.image_id)}`, {
          method: "DELETE",
        });
        if (!res.ok) {
          const err = await extractApiError(res);
          throw new Error(err.message);
        }
        showToast("Snapshot record removed.");
        await refreshAll();
      } catch (err) {
        showToast(
          `Error deleting snapshot record: ${err instanceof Error ? err.message : String(err)}`,
          "error",
        );
      }
    },
    [confirmAction, refreshAll, showToast],
  );

  const loadNoteIntoBuilder = useCallback(
    (note: ScratchpadNoteDetailView) => {
      if (!note?.content) return;
      setBuilderDraft((prev) => ({ ...prev, prompt: note.content }));
      showToast(`Loaded '${note.title}' into Builder prompt.`);
      router.push("/");
    },
    [router, showToast],
  );

  const deleteScratchpadNote = useCallback(
    async (noteSection: ScratchpadSection, filename: string, title?: string) => {
      const displayTitle = title || filename;
      const accepted = await confirmAction({
        title: "Delete Note",
        message: `Permanently delete "${displayTitle}" from ${
          "config/raw"
        }?`,
        confirmLabel: "Delete",
        destructive: true,
      });
      if (!accepted) return;

      try {
        const res = await fetch(
          `/api/scratchpad/notes/${encodeURIComponent(filename)}?section=${encodeURIComponent(noteSection)}`,
          { method: "DELETE" },
        );
        if (!res.ok) {
          const err = await extractApiError(res);
          throw new Error(err.message);
        }
        setScratchpadCatalog((prev) => ({
          ...prev,
          raw: (prev.raw ?? []).filter((n) => n.filename !== filename),
        }));
        setSelectedNotes((prev) =>
          prev[noteSection]?.filename === filename
            ? { ...prev, [noteSection]: null }
            : prev,
        );
        showToast(`Deleted "${displayTitle}".`);
      } catch (err) {
        showToast(
          `Delete failed: ${err instanceof Error ? err.message : String(err)}`,
          "error",
        );
      }
    },
    [confirmAction, showToast],
  );

  const refreshT3Connect = useCallback(async () => {
    if (pathnameRef.current !== "/sandboxes" || t3ConnectActionBusyRef.current) return;
    const generation = ++t3ConnectGeneration.current;
    t3ConnectController.current?.abort();
    const controller = new AbortController();
    t3ConnectController.current = controller;
    const linkGenerationsAtStart = new Map(t3ConnectLinkGenerations.current);
    try {
      const data = await requestT3Connect<T3ConnectView>("/api/t3-connect", { signal: controller.signal });
      if (generation === t3ConnectGeneration.current) {
        setT3Connect((current) => {
          const links = data.links.map((link) => {
            const requestedAt = linkGenerationsAtStart.get(link.sandbox_id) ?? 0;
            const latest = t3ConnectLinkGenerations.current.get(link.sandbox_id) ?? 0;
            return latest === requestedAt ? link : current.links.find((existing) => existing.sandbox_id === link.sandbox_id) ?? link;
          });
          return { ...data, links };
        });
        setT3ConnectFetchError(null);
      }
    } catch (err) {
      if (controller.signal.aborted) return;
      const message = err instanceof Error ? err.message : "Request failed";
      setT3ConnectFetchError(message);
      showToast(`T3 Connect status unavailable: ${message}`, "error");
    }
  }, [showToast]);

  useEffect(() => {
    if (pathname !== "/sandboxes") return;
    void refreshT3Connect();
    return () => {
      ++t3ConnectGeneration.current;
      t3ConnectController.current?.abort();
    };
  }, [pathname, refreshT3Connect]);

  useEffect(() => {
    if (pathname !== "/sandboxes" || t3ConnectBusy) return;
    const timer = setInterval(() => void refreshT3Connect(), t3ConnectNeedsPolling(t3Connect) ? 3000 : 20000);
    return () => clearInterval(timer);
  }, [pathname, refreshT3Connect, t3Connect, t3ConnectBusy]);

  const runT3ConnectAction = useCallback(async (path: string, method: string) => {
    if (t3ConnectActionBusyRef.current || t3ConnectBusyLinksRef.current.size > 0) return;
    t3ConnectActionBusyRef.current = true;
    setT3ConnectBusy(true);
    const generation = ++t3ConnectGeneration.current;
    t3ConnectController.current?.abort();
    try {
      const data = await requestT3Connect<T3ConnectView>(path, { method });
      if (generation === t3ConnectGeneration.current && pathnameRef.current === "/sandboxes") {
        setT3Connect(data);
        setT3ConnectFetchError(null);
      }
    } catch (err) {
      if (pathnameRef.current === "/sandboxes") showToast(`T3 Connect action failed: ${err instanceof Error ? err.message : "Request failed"}`, "error");
    } finally {
      t3ConnectActionBusyRef.current = false;
      setT3ConnectBusy(false);
    }
  }, [showToast]);

  const startT3ConnectLogin = useCallback(() => runT3ConnectAction("/api/t3-connect/login", "POST"), [runT3ConnectAction]);
  const cancelT3ConnectLogin = useCallback(() => runT3ConnectAction("/api/t3-connect/login", "DELETE"), [runT3ConnectAction]);
  const disconnectT3Connect = useCallback(() => runT3ConnectAction("/api/t3-connect/disconnect", "POST"), [runT3ConnectAction]);

  const setSandboxT3Connect = useCallback(async (sandboxId: string, enabled: boolean, profile?: string | null) => {
    if (pathnameRef.current !== "/sandboxes" || t3ConnectActionBusyRef.current || t3ConnectBusyLinksRef.current.has(sandboxId)) return;
    if (enabled && t3Connect.status === "disconnect_pending") {
      showToast("T3 Connect is disconnecting. Linking is unavailable until cleanup completes.", "error");
      return;
    }
    t3ConnectBusyLinksRef.current.add(sandboxId);
    t3ConnectLinkGenerations.current.set(sandboxId, (t3ConnectLinkGenerations.current.get(sandboxId) ?? 0) + 1);
    setT3ConnectBusyLinks((current) => [...current, sandboxId]);
    try {
      const link = await requestT3Connect<T3ConnectLink>(t3ConnectSandboxPath(sandboxId), {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ enabled, profile: profile ?? null }),
      });
      if (pathnameRef.current !== "/sandboxes") return;
      setT3Connect((current) => ({ ...current, links: [...current.links.filter((item) => item.sandbox_id !== sandboxId), link] }));
      if (link.error) showToast(`Sandbox is running; T3 Connect ${link.status}: ${safeT3ConnectMessage(link.error)}`, "error");
      else showToast(enabled ? "T3 Connect link requested." : "T3 Connect unlink requested.", "success");
      void refreshT3Connect();
    } catch (err) {
      if (pathnameRef.current === "/sandboxes") showToast(`Could not update T3 Connect: ${err instanceof Error ? err.message : "Request failed"}`, "error");
    } finally {
      t3ConnectBusyLinksRef.current.delete(sandboxId);
      setT3ConnectBusyLinks((current) => current.filter((id) => id !== sandboxId));
    }
  }, [t3ConnectBusyLinks, t3Connect.status, showToast, refreshT3Connect]);

  const value = useMemo<DashboardContextValue>(
    () => ({
      loading,
      autoRefresh,
      setAutoRefresh,
      searchQuery,
      setSearchQuery,
      selectedProfile,
      selectProfile,
      profiles,
      profilesLoaded,
      version,
      dashboardCommit,
      apps,
      appsRefreshing,
      primes,
      primesRefreshing,
      models,
      repoCatalog,
      repoRefreshing,
      sandboxes,
      sandboxesRefreshing,
      sandboxCosts,
      costsLoading,
      costsFetchedAt,
      snapshots,
      snapshotsRefreshing,
      builderDraft,
      setBuilderDraft,
      builderSubmitting,
      activeLaunch,
      trackLaunch,
      dismissActiveLaunch,
      scratchpadCatalog,
      scratchpadLoaded,
      issueEditor,
      scratchpadLoading,
      selectedNotes,
      setSelectedNotes,
      factorySettings,
      setFactorySettings,
      rawDraft,
      setRawDraft,
      refreshAll,
      refreshApps,
      refreshPrimes,
      refreshSandboxes,
      refreshSnapshots,
      refreshSandboxCosts,
      refreshGithubRepos,
      fetchScratchpadNotes,
      refreshScratchpadNotes,
      selectScratchpadNote,
      deleteScratchpadNote,
      loadNoteIntoBuilder,
      submitAppPrompt,
      openFactoryApp,
      relaunchFactoryApp,
      deleteFactoryApp,
      terminateSandbox,
      deleteSnapshotRecord,
      t3Connect,
      t3ConnectFetchError,
      t3ConnectBusy,
      t3ConnectBusyLinks,
      refreshT3Connect,
      startT3ConnectLogin,
      cancelT3ConnectLogin,
      disconnectT3Connect,
      setSandboxT3Connect,
      openFreshLaunchModal: () => setFreshModalOpen(true),
      openSnapshotModal: (target) => setSnapshotTarget(target),
      openLaunchFromSnapshotModal: (target) => setLaunchSnapshotTarget(target),
      openT3LinksModal: (target) => setT3LinksTarget(target),
      showToast,
    }),
    [
      loading,
      autoRefresh,
      searchQuery,
      selectedProfile,
      selectProfile,
      profiles,
      profilesLoaded,
      version,
      dashboardCommit,
      apps,
      appsRefreshing,
      primes,
      primesRefreshing,
      models,
      repoCatalog,
      repoRefreshing,
      sandboxes,
      sandboxesRefreshing,
      sandboxCosts,
      costsLoading,
      costsFetchedAt,
      snapshots,
      snapshotsRefreshing,
      builderDraft,
      builderSubmitting,
      activeLaunch,
      trackLaunch,
      dismissActiveLaunch,
      scratchpadCatalog,
      scratchpadLoaded,
      issueEditor,
      scratchpadLoading,
      selectedNotes,
      factorySettings,
      rawDraft,
      refreshAll,
      refreshApps,
      refreshPrimes,
      refreshSandboxes,
      refreshSnapshots,
      refreshSandboxCosts,
      refreshGithubRepos,
      fetchScratchpadNotes,
      refreshScratchpadNotes,
      selectScratchpadNote,
      deleteScratchpadNote,
      loadNoteIntoBuilder,
      submitAppPrompt,
      openFactoryApp,
      relaunchFactoryApp,
      deleteFactoryApp,
      terminateSandbox,
      deleteSnapshotRecord,
      t3Connect,
      t3ConnectFetchError,
      t3ConnectBusy,
      t3ConnectBusyLinks,
      refreshT3Connect,
      startT3ConnectLogin,
      cancelT3ConnectLogin,
      disconnectT3Connect,
      setSandboxT3Connect,
      showToast,
    ],
  );

  return (
    <DashboardContext.Provider value={value}>
      {children}

      <FreshSandboxModal
        open={freshModalOpen}
        profiles={profiles}
        selectedProfile={selectedProfile}
        t3Connect={t3Connect}
        defaultRepository={launchRepositoryName(factorySettings?.default_repository, factorySettings?.org ?? repoCatalog.org)}
        onClose={() => setFreshModalOpen(false)}
        onToast={showToast}
        onLaunched={(result, logs) => {
          setFreshModalOpen(false);
          setResultModalState({ result, logs });
        }}
      />

      <SnapshotCreateModal
        target={snapshotTarget}
        onClose={() => setSnapshotTarget(null)}
        onToast={showToast}
        onCaptured={() => refreshAll()}
      />

      <SnapshotLaunchModal
        target={launchSnapshotTarget}
        profiles={profiles}
        selectedProfile={selectedProfile}
        onClose={() => setLaunchSnapshotTarget(null)}
        onToast={showToast}
        onLaunched={(result) => {
          setLaunchSnapshotTarget(null);
          setResultModalState({ result, logs: [] });
        }}
      />

      <LaunchResultModal
        result={resultModalState.result}
        logs={resultModalState.logs}
        onClose={() => setResultModalState({ result: null, logs: [] })}
        onViewSandboxes={() => {
          setResultModalState({ result: null, logs: [] });
          router.push("/sandboxes");
          void refreshAll();
        }}
        onToast={showToast}
      />

      <T3LinksModal
        target={t3LinksTarget}
        t3Connect={t3Connect}
        t3ConnectFetchError={t3ConnectFetchError}
        t3ConnectBusy={t3ConnectBusy}
        t3ConnectBusyLinks={t3ConnectBusyLinks}
        onLogin={startT3ConnectLogin}
        onCancelLogin={cancelT3ConnectLogin}
        onDisconnect={disconnectT3Connect}
        onSetConnected={(sandboxId, enabled, profile) => void setSandboxT3Connect(sandboxId, enabled, profile)}
        onClose={() => setT3LinksTarget(null)}
        onToast={showToast}
        onLinkGenerated={(sandboxId, url) => {
          setSandboxes((prev) =>
            prev.map((item) =>
              item.id === sandboxId ? { ...item, t3_pair_url: url } : item,
            ),
          );
          setT3LinksTarget((prev) =>
            prev && prev.id === sandboxId ? { ...prev, t3_pair_url: url } : prev,
          );
        }}
      />

      <ConfirmDialog
        options={confirmState?.options ?? null}
        onConfirm={() => {
          confirmState?.resolve(true);
          setConfirmState(null);
        }}
        onCancel={() => {
          confirmState?.resolve(false);
          setConfirmState(null);
        }}
      />

      <ToastViewport toast={toast} onDismiss={() => setToast(null)} />
    </DashboardContext.Provider>
  );
}
