"use client";

import { useEffect, useMemo, useRef, useState, useSyncExternalStore } from "react";
import {
  buildFreshOptionPayload,
  initialFreshOptionValues,
  type LaunchOptionValues,
  type LaunchResponse,
  type ProfileInfo,
  type TrustedDevice,
} from "@dashboard/types";
import { Box, Code2, Loader2, Plus, X } from "lucide-react";
import { consumeSseStream, copyToClipboard, extractApiError, formatUsdCost } from "@/lib/format";
import { hostDirectFetch } from "@/lib/host-direct";
import {
  BillingSummaryController,
  canLaunchWithProfileUsage,
  isProfileUsageOverThreshold,
  lowestUsageProfile,
  recordedUsageForProfile,
} from "@/lib/billing";
import { resolveT3ConnectLaunchChoice, type T3ConnectView } from "@/lib/t3-connect";
import { createSignInEligibilityObserver, emptySignInEligibility, signInEligibilityReady } from "@/lib/launch-sign-in-preview";
import { PROVIDER_UI_LIST } from "@/lib/provider-ui";
import {
  buildLaunchSignIns,
  effectiveLaunchChoices,
  initialLaunchChoices,
  launchRefusal,
  type LaunchSignInChoice,
} from "@/lib/sign-ins/launch-accounts";
import {
  LAUNCH_RECONNECTING_MESSAGE,
  isStreamTimeoutError,
  launchRefusalFromStreamError,
  recoverLaunch,
  waitForRetry,
} from "@/lib/launch-recovery";
import { BlockedNotice } from "@/components/blocked-notice";
import { useBlockedReason } from "@/hooks/use-setup-checklist";
import { LaunchSignInPreview } from "./launch-sign-in-preview";
import { FreshDialogLaunchOptions, ProfileOptionSelect, SandboxBackendSelect } from "./launch-option-controls";
import { trustedDevicesApi } from "@/lib/trusted-devices-api";

export const ACTIVE_LAUNCH_KEYS = {
  modal: "factory.modal.active-launch",
  openshell: "factory.openshell.active-launch",
  docker: "factory.docker.active-launch",
} as const;

export type TrackedBackend = keyof typeof ACTIVE_LAUNCH_KEYS;

export const LAUNCH_APIS: Record<TrackedBackend, string> = {
  modal: "/api/modal-launches",
  openshell: "/api/sandbox-launches",
  docker: "/api/docker-launches",
};

export function trackedBackendName(backend: string): TrackedBackend | null {
  return backend === "modal" || backend === "openshell" || backend === "docker" ? backend : null;
}

function subscribeBrowserReconnectWake(wake: () => void): () => void {
  if (typeof window === "undefined" || typeof document === "undefined") return () => {};
  const onVisible = () => {
    if (document.visibilityState === "visible") wake();
  };
  window.addEventListener("online", wake);
  document.addEventListener("visibilitychange", onVisible);
  return () => {
    window.removeEventListener("online", wake);
    document.removeEventListener("visibilitychange", onVisible);
  };
}

function activeLaunchStorage(): Storage | null {
  try {
    return typeof window === "undefined" ? null : window.localStorage;
  } catch {
    return null;
  }
}

function readActiveLaunch(backend: TrackedBackend): string | null {
  return activeLaunchStorage()?.getItem(ACTIVE_LAUNCH_KEYS[backend]) ?? null;
}

function writeActiveLaunch(backend: TrackedBackend, launchId: string): void {
  activeLaunchStorage()?.setItem(ACTIVE_LAUNCH_KEYS[backend], launchId);
}

function clearActiveLaunch(backend: TrackedBackend): void {
  activeLaunchStorage()?.removeItem(ACTIVE_LAUNCH_KEYS[backend]);
}

/** Build the launch-option payload and force Docker/OpenShell onto their fixed shared-image defaults. */
export function buildBackendOptionPayload(
  values: LaunchOptionValues,
  mode: "repo" | "standalone",
  backend: string,
  backendDevice: string,
): LaunchOptionValues {
  const payload = buildFreshOptionPayload(values, mode);
  // A Docker Cloud size applies only to a Docker launch; a size chosen before switching backend is not sent.
  if (backend !== "docker") payload.docker_size = null;
  if (backend === "openshell" || backend === "docker") {
    payload.vm = false;
    payload.memory = null;
    payload.profile = null;
    payload.backend = backend;
    payload.backend_device = backend === "openshell" ? backendDevice : null;
  }
  return payload;
}

function browserLaunchId(): string {
  if (typeof crypto !== "undefined" && typeof crypto.randomUUID === "function") {
    return crypto.randomUUID();
  }
  return `launch-${Date.now()}-${Math.random().toString(36).slice(2, 10)}`;
}

export interface FreshSandboxModalProps {
  open: boolean;
  profiles: ProfileInfo[];
  selectedProfile: string;
  onClose: () => void;
  onToast: (message: string, type?: "info" | "error" | "success") => void;
  onLaunched: (result: LaunchResponse, logs: string[]) => void;
  t3Connect: T3ConnectView;
  /** Default Repository as typed in this form (bare name inside the org); empty when none is set. */
  defaultRepository?: string;
}

export function FreshSandboxModal(props: FreshSandboxModalProps) {
  if (!props.open) return null;
  return <FreshSandboxModalContent {...props} />;
}

function FreshSandboxModalContent({
  profiles,
  selectedProfile,
  onClose,
  onToast,
  onLaunched,
  t3Connect,
  defaultRepository = "",
}: FreshSandboxModalProps) {
  const modalLaunchBlocked = useBlockedReason("launch-sandbox") !== null;
  const activeProf = profiles.find((p) => p.active)?.name || profiles[0]?.name || "";
  const defaultProfile = selectedProfile !== "all" ? selectedProfile : activeProf;
  const [mode, setMode] = useState<"repo" | "standalone">("repo");
  const [optionValues, setOptionValues] = useState<LaunchOptionValues>(() => ({
    ...initialFreshOptionValues(),
    profile: defaultProfile,
  }));
  const backend = typeof optionValues.backend === "string" ? optionValues.backend : "modal";
  const backendDevice = typeof optionValues.backend_device === "string" ? optionValues.backend_device : "";
  const openShell = backend === "openshell";
  const docker = backend === "docker";
  // Docker Cloud and OpenShell are durable, non-Modal backends: no Modal launch gate, profile, or sign-in preview.
  const nonModalBackend = openShell || docker;
  const trackedBackend = trackedBackendName(backend);
  const launchBlocked = !nonModalBackend && modalLaunchBlocked;
  const [launchApi, setLaunchApi] = useState<string | null>(null);
  const launchApiBase = launchApi ?? (trackedBackend ? LAUNCH_APIS[trackedBackend] : null);
  const [devices, setDevices] = useState<TrustedDevice[]>([]);
  const [devicesError, setDevicesError] = useState<string | null>(null);
  const [devicesLoading, setDevicesLoading] = useState(false);
  const profile = typeof optionValues.profile === "string" ? optionValues.profile : "";
  const [profileTouched, setProfileTouched] = useState(false);
  const [acceptedProfile, setAcceptedProfile] = useState<string | null>(null);
  const allProfilesController = useMemo(() => new BillingSummaryController("all"), []);
  const allProfilesState = useSyncExternalStore(
    allProfilesController.subscribe,
    allProfilesController.getSnapshot,
    allProfilesController.getSnapshot,
  );
  const profileController = useMemo(() => new BillingSummaryController(profile), [profile]);
  const profileState = useSyncExternalStore(
    profileController.subscribe,
    profileController.getSnapshot,
    profileController.getSnapshot,
  );
  const autoSelectionApplies = selectedProfile === "all" && profiles.length >= 2 && !profileTouched;
  const allProfilesActive = selectedProfile === "all" && profiles.length >= 2;
  const usageProfileNames = profiles.map((item) => item.name);
  const automaticSelection = allProfilesActive
    ? lowestUsageProfile(allProfilesState.data, usageProfileNames, activeProf)
    : null;

  useEffect(() => {
    if (!allProfilesActive || allProfilesState.data) return;
    void allProfilesController.refresh();
    return () => allProfilesController.dispose();
  }, [allProfilesActive, allProfilesController, allProfilesState.data]);

  useEffect(() => {
    const allUsage = recordedUsageForProfile(profile, allProfilesState.data, null);
    if (!profile || allUsage || profileState.data ||
      (allProfilesActive && !allProfilesState.data && !allProfilesState.error)) return;
    void profileController.refresh();
    return () => profileController.dispose();
  }, [allProfilesActive, allProfilesState.data, allProfilesState.error, profile, profileController, profileState.data]);

  useEffect(() => {
    if (!autoSelectionApplies || !automaticSelection || automaticSelection.profile === profile) return;
    // The controller result is external state; sync the form's selected profile to it.
    setAcceptedProfile(null);
    setOptionValues((previous) => ({ ...previous, profile: automaticSelection.profile }));
  }, [autoSelectionApplies, automaticSelection, profile]);

  useEffect(() => () => {
    allProfilesController.dispose();
    profileController.dispose();
  }, [allProfilesController, profileController]);

  useEffect(() => {
    if (!openShell) return;
    const controller = new AbortController();
    setDevicesLoading(true);
    setDevicesError(null);
    trustedDevicesApi
      .list(controller.signal)
      .then((response) => setDevices(response.devices))
      .catch((error) => {
        if (error instanceof DOMException && error.name === "AbortError") return;
        setDevicesError(error instanceof Error ? error.message : "Trusted Devices could not be loaded.");
      })
      .finally(() => setDevicesLoading(false));
    return () => controller.abort();
  }, [openShell]);

  useEffect(() => {
    if (!trackedBackend) return;
    const saved = readActiveLaunch(trackedBackend);
    if (!saved) return;
    const controller = new AbortController();
    setLaunchId(saved);
    setSubmitting(true);
    setCancelling(false);
    setCancelled(false);
    setReconnecting(true);
    setLogs([]);
    void recoverTrackedLaunch(
      trackedBackend,
      LAUNCH_APIS[trackedBackend],
      saved,
      [],
      controller.signal,
    );
    return () => controller.abort();
    // The saved launch is reconciled once per backend; handleLaunch follows its own request.
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [trackedBackend]);

  const recordedUsage = recordedUsageForProfile(
    profile,
    allProfilesState.data,
    profileState.data,
  );
  const usageOverLimit = !nonModalBackend && isProfileUsageOverThreshold(recordedUsage);
  const acceptedUsage = acceptedProfile === profile;
  const [repo, setRepo] = useState(defaultRepository);
  const [githubBranch, setGithubBranch] = useState("main");
  const [name, setName] = useState("");
  const [testing, setTesting] = useState(false);
  // Starts unchecked for every fresh launch; keeps the operator's explicit choice after they touch it.
  const [t3ConnectChoice, setT3ConnectChoice] = useState<boolean | null>(null);
  const t3ConnectRequested = resolveT3ConnectLaunchChoice(t3Connect, t3ConnectChoice);
  const [submitting, setSubmitting] = useState(false);
  const [reconnecting, setReconnecting] = useState(false);
  const [logs, setLogs] = useState<string[]>([]);
  const [launchId, setLaunchId] = useState<string | null>(null);
  const [cancelling, setCancelling] = useState(false);
  const [cancelled, setCancelled] = useState(false);
  const logPinnedRef = useRef(true);
  const launchControllersRef = useRef<Set<AbortController>>(new Set());
  const [signInView, setSignInView] = useState(emptySignInEligibility);
  const [signInObserver] = useState(() => createSignInEligibilityObserver((...args) => fetch(...args), setSignInView));
  const [signInChoices, setSignInChoices] = useState<Record<string, LaunchSignInChoice>>(() =>
    initialLaunchChoices(PROVIDER_UI_LIST.map((entry) => entry.id)),
  );
  const [signInIssues, setSignInIssues] = useState<Partial<Record<string, string>>>({});
  const signInReady = signInEligibilityReady(signInView);
  const activeSignInChoices = effectiveLaunchChoices(signInChoices, signInView.byProvider);
  // No selection is submitted until eligibility answers: loading and error states disable the launch.
  const canLaunch = canLaunchWithProfileUsage(usageOverLimit, acceptedUsage, submitting, launchBlocked, signInReady);

  useEffect(() => {
    void signInObserver.load();
    return () => signInObserver.cancel();
  }, [signInObserver]);

  useEffect(() => () => {
    for (const controller of launchControllersRef.current) controller.abort();
    launchControllersRef.current.clear();
  }, []);

  function recoverTrackedLaunch(
    launchBackend: TrackedBackend,
    launchApi: string,
    launchIdToRecover: string,
    initialLogs: string[],
    signal: AbortSignal,
  ): Promise<void> {
    const active = () => !signal.aborted;
    return recoverLaunch({
      launchApi,
      launchId: launchIdToRecover,
      initialLogs,
      signal,
      wait: (ms, waitSignal) =>
        waitForRetry(ms, { signal: waitSignal, subscribeWake: subscribeBrowserReconnectWake }),
      callbacks: {
        onStarted: ({ launchId: startedId, launchApi: startedApi }) => {
          if (!active()) return;
          setLaunchId(startedId);
          writeActiveLaunch(launchBackend, startedId);
          if (startedApi) setLaunchApi(startedApi);
        },
        onLogs: (nextLogs) => {
          if (!active()) return;
          setLogs(nextLogs);
        },
        onReconnecting: (value) => {
          if (!active()) return;
          setReconnecting(value);
        },
        onClearAttempt: () => {
          clearActiveLaunch(launchBackend);
        },
        onLaunched: (response, mergedLogs) => {
          if (!active()) return;
          setReconnecting(false);
          setSubmitting(false);
          setCancelling(false);
          setLogs(mergedLogs);
          onLaunched(response, mergedLogs);
        },
        onFailure: (refusal, mergedLogs) => {
          if (!active()) return;
          setReconnecting(false);
          setSubmitting(false);
          setCancelling(false);
          if (refusal.kind === "account") {
            setSignInIssues({ [refusal.provider]: refusal.message });
            setLogs([]);
            void signInObserver.load();
            return;
          }
          setLogs([...mergedLogs, `❌ ${refusal.message}`]);
          onToast(refusal.message, "error");
        },
        onCancelled: (kind, detail, mergedLogs) => {
          if (!active()) return;
          setReconnecting(false);
          setSubmitting(false);
          setCancelling(false);
          setCancelled(true);
          setLogs([...mergedLogs, `${kind === "cleanup_pending" ? "⚠️" : "🛑"} ${detail}`]);
          if (kind === "cleanup_pending") onToast(detail, "error");
        },
        onUnavailable: (message) => {
          if (!active()) return;
          setReconnecting(false);
          setSubmitting(false);
          setCancelling(false);
          setLogs((current) => [...current, `❌ ${message}`]);
        },
      },
    });
  }

  const logBoxRef = useRef<HTMLDivElement | null>(null);

  useEffect(() => {
    if (logPinnedRef.current && logBoxRef.current) {
      logBoxRef.current.scrollTop = logBoxRef.current.scrollHeight;
    }
  }, [logs]);

  async function handleLaunch() {
    if (!canLaunch) return;
    if (mode === "repo" && !repo.trim()) {
      onToast("Target repository is required in repository mode.", "error");
      return;
    }
    if (mode === "standalone" && !name.trim()) {
      onToast("Sandbox App Name is required in standalone mode.", "error");
      return;
    }
    if (openShell && !backendDevice) {
      onToast("Select a qualified Trusted Device for the OpenShell sandbox.", "error");
      return;
    }
    const signIns = buildLaunchSignIns(activeSignInChoices, signInView.byProvider);
    if (!signIns.ok) {
      setSignInIssues(signIns.issues);
      return;
    }
    setSignInIssues({});

    const requestBackend = trackedBackend;
    const requestId = requestBackend ? browserLaunchId() : null;
    const clearRequestedLaunch = () => {
      if (requestBackend) clearActiveLaunch(requestBackend);
    };
    setSubmitting(true);
    setReconnecting(false);
    setCancelling(false);
    setCancelled(false);
    setLaunchApi(null);
    if (requestId && requestBackend) {
      setLaunchId(requestId);
      writeActiveLaunch(requestBackend, requestId);
    }
    const streamLogs: string[] = ["Initiating sandbox launch pipeline..."];
    setLogs(streamLogs);
    const optionPayload = buildBackendOptionPayload(optionValues, mode, backend, backendDevice);
    const controller = new AbortController();
    launchControllersRef.current.add(controller);
    const releaseController = () => {
      launchControllersRef.current.delete(controller);
    };
    let recoveryLaunchId = requestId;
    let recoveryLaunchApi = requestBackend ? LAUNCH_APIS[requestBackend] : null;
    let handedToRecovery = false;
    let completed = false;
    let wasCancelled = false;
    let streamFailure: string | null = null;
    let streamTimedOut = false;

    const recoverSameAttempt = async () => {
      if (!requestBackend || !requestId || controller.signal.aborted) return;
      handedToRecovery = true;
      setReconnecting(true);
      await recoverTrackedLaunch(
        requestBackend,
        recoveryLaunchApi || LAUNCH_APIS[requestBackend],
        recoveryLaunchId || requestId,
        [...streamLogs],
        controller.signal,
      );
    };

    try {
      let res: Response;
      try {
        res = await hostDirectFetch("/api/sandboxes/stream", {
          method: "POST",
          headers: { "Content-Type": "application/json" },
          body: JSON.stringify({
            sign_ins: signIns.sign_ins,
            mode,
            repo: mode === "repo" ? repo.trim() : null,
            github_branch: githubBranch.trim() || "main",
            testing,
            name: name.trim() || null,
            t3_connect: t3ConnectRequested,
            launch_id: requestId,
            ...optionPayload,
          }),
          signal: controller.signal,
        });
      } catch (error) {
        if (controller.signal.aborted) return;
        if (requestBackend && requestId) {
          await recoverSameAttempt();
          return;
        }
        throw error;
      }

      if (!res.ok) {
        clearRequestedLaunch();
        const refusal = launchRefusal(res.status, await res.json().catch(() => null), `Server error (${res.status})`);
        if (refusal.kind === "account") {
          // The launch never started: keep every selection, and say why beside that Provider.
          setSignInIssues({ [refusal.provider]: refusal.message });
          setLogs([]);
          void signInObserver.load();
          return;
        }
        throw new Error(refusal.message);
      }

      try {
        await consumeSseStream(res, (evt) => {
          if (evt.type === "started") {
            recoveryLaunchId = evt.launch_id;
            recoveryLaunchApi = evt.launch_api || recoveryLaunchApi;
            setLaunchId(evt.launch_id);
            if (requestBackend) writeActiveLaunch(requestBackend, evt.launch_id);
            setLaunchApi(evt.launch_api || (requestBackend ? LAUNCH_APIS[requestBackend] : null));
          } else if (evt.type === "log") {
            streamLogs.push(evt.message);
            setLogs([...streamLogs]);
          } else if (evt.type === "done") {
            completed = true;
            setReconnecting(false);
            clearRequestedLaunch();
            setLogs([...streamLogs]);
            onLaunched(evt.response, [...streamLogs]);
          } else if (evt.type === "cancelled") {
            completed = true;
            wasCancelled = true;
            clearRequestedLaunch();
            setCancelled(true);
            streamLogs.push(`🛑 ${evt.detail || "Launch cancelled."}`);
            setLogs([...streamLogs]);
          } else if (evt.type === "cleanup_pending") {
            completed = true;
            wasCancelled = true;
            clearRequestedLaunch();
            setCancelled(true);
            streamLogs.push(`⚠️ ${evt.detail || "Cancellation requested; cleanup is pending on the device."}`);
            setLogs([...streamLogs]);
          } else if (evt.type === "error") {
            if (requestBackend && requestId && isStreamTimeoutError(evt)) {
              // The stream timed out while the attempt may still be running. Confirm through the record.
              streamTimedOut = true;
              return;
            }
            clearRequestedLaunch();
            // A refused account arrives as the 409 body the HTTP route would have sent; any other error is its text.
            const refusal = launchRefusalFromStreamError(evt.detail, evt.structured, "Fresh sandbox launch failed");
            if (refusal.kind === "account") {
              // The launch never started: keep every selection, and say why beside that Provider.
              completed = true;
              setSignInIssues({ [refusal.provider]: refusal.message });
              setLogs([]);
              void signInObserver.load();
              return;
            }
            streamFailure = refusal.message;
            throw new Error(streamFailure);
          }
        });
      } catch (error) {
        if (controller.signal.aborted) return;
        if (streamFailure) throw new Error(streamFailure);
        if (completed) return;
        if (requestBackend && requestId) {
          await recoverSameAttempt();
          return;
        }
        throw error;
      }

      if (streamTimedOut && requestBackend && requestId) {
        await recoverSameAttempt();
        return;
      }
      if (streamFailure) throw new Error(streamFailure);
      if (!completed) {
        if (requestBackend && requestId) {
          await recoverSameAttempt();
          return;
        }
        throw new Error("Connection closed before provisioning completed.");
      }
      if (wasCancelled) return;
    } catch (err) {
      if (controller.signal.aborted) return;
      const msg = err instanceof Error ? err.message : String(err);
      streamLogs.push(`❌ ${msg}`);
      setLogs([...streamLogs]);
      if (!requestBackend || requestBackend === "modal") await signInObserver.load();
    } finally {
      if (!handedToRecovery && !controller.signal.aborted) {
        setSubmitting(false);
        setCancelling(false);
      }
      releaseController();
    }
  }

  async function handleCancelLaunch() {
    if (!launchId || !launchApiBase || cancelling) return;
    setCancelling(true);
    setLogs((current) => [...current, "Cancellation requested; stopping the launch and cleaning up…"]);
    try {
      const response = await fetch(`${launchApiBase}/${launchId}/cancel`, { method: "POST" });
      if (!response.ok) {
        const err = await extractApiError(response);
        throw new Error(err.message);
      }
    } catch (error) {
      setCancelling(false);
      const message = error instanceof Error ? error.message : "Cancellation failed.";
      setLogs((current) => [...current, `❌ ${message}`]);
      onToast(message, "error");
    }
  }

  return (
    <div
      role="dialog"
      aria-modal="true"
      aria-label="Launch Fresh Sandbox"
      className="fixed inset-0 z-50 overflow-y-auto bg-ink/50 backdrop-blur-xs flex items-end sm:items-center justify-center p-2 sm:p-4"
      onClick={() => {
        if (!submitting) onClose();
      }}
    >
      <div
        className="bg-canvas border border-hairline rounded-2xl max-w-lg w-full p-4 sm:p-6 shadow-2xl flex flex-col max-h-[92dvh] overflow-hidden"
        onClick={(e) => e.stopPropagation()}
      >
        <div className="flex items-center justify-between border-b border-hairline pb-3 sm:pb-4 flex-shrink-0">
          <h3 className="text-base font-semibold text-ink flex items-center gap-2">
            <Plus className="w-5 h-5 text-primary" />
            Launch Fresh Sandbox
          </h3>
          <button
            type="button"
            disabled={submitting}
            onClick={onClose}
            aria-label="Close modal"
            className="p-1.5 -mr-1 text-muted hover:text-ink disabled:opacity-40"
          >
            <X className="w-4 h-4" />
          </button>
        </div>

        {/* Fieldsets have a browser-managed content box; let a regular flex child own scrolling. */}
        <div className="flex-1 min-h-0 min-w-0 w-full overflow-y-auto overscroll-contain py-4">
          <fieldset disabled={submitting} className="min-w-0 w-full space-y-4">
            <div className="grid grid-cols-2 gap-2 bg-surface-soft p-1 rounded-xl border border-hairline text-xs font-medium">
              <button
                type="button"
                onClick={() => setMode("repo")}
                className={`py-2 px-2 rounded-lg transition-colors flex items-center justify-center gap-1.5 ${
                  mode === "repo"
                    ? "bg-primary text-on-primary shadow-xs"
                    : "text-muted hover:text-ink"
                }`}
              >
                <Code2 className="w-3.5 h-3.5 flex-shrink-0" />
                <span className="truncate">Repository Sandbox</span>
              </button>
              <button
                type="button"
                onClick={() => setMode("standalone")}
                className={`py-2 px-2 rounded-lg transition-colors flex items-center justify-center gap-1.5 ${
                  mode === "standalone"
                    ? "bg-primary text-on-primary shadow-xs"
                    : "text-muted hover:text-ink"
                }`}
              >
                <Box className="w-3.5 h-3.5 flex-shrink-0" />
                <span className="truncate">Standalone Sandbox</span>
              </button>
            </div>

            <SandboxBackendSelect
              backend={backend}
              device={backendDevice}
              devices={devices}
              onBackendChange={(next) => {
                setOptionValues((previous) => ({
                  ...previous,
                  backend: next,
                  backend_device: next === "openshell" ? previous.backend_device : null,
                }));
              }}
              onDeviceChange={(next) => setOptionValues((previous) => ({ ...previous, backend_device: next }))}
            />
            {openShell && devicesLoading && (
              <p className="-mt-2 text-[11px] text-muted" aria-live="polite">Loading Trusted Devices…</p>
            )}
            {openShell && devicesError && (
              <p className="-mt-2 text-[11px] text-error" role="alert">{devicesError}</p>
            )}

            {!nonModalBackend && (
              <>
                <ProfileOptionSelect
                  profiles={profiles}
                  value={profile}
                  onChange={(nextProfile) => {
                    setProfileTouched(true);
                    setAcceptedProfile(null);
                    setOptionValues((prev) => ({ ...prev, profile: nextProfile }));
                  }}
                />
                {autoSelectionApplies && (
                  <p className="-mt-3 text-[11px] text-muted" aria-live="polite">
                    {automaticSelection
                      ? `Lowest Recorded Usage: ${automaticSelection.profile} · ${formatUsdCost(automaticSelection.usage.metered_cost_usd)} this month`
                      : allProfilesState.loading || (!allProfilesState.data && !allProfilesState.error)
                        ? "Recorded Usage loading…"
                        : `Recorded Usage unavailable; using ${activeProf}`}
                  </p>
                )}
              </>
            )}

            {mode === "repo" ? (
              <div className="space-y-3">
                <div>
                  <label className="block text-xs font-medium text-muted mb-1">
                    Target Repository (-r / --repo) <span className="text-error">*</span>
                  </label>
                  <input
                    type="text"
                    value={repo}
                    onChange={(e) => setRepo(e.target.value)}
                    placeholder="software-factory"
                    className="w-full bg-surface-soft border border-hairline rounded-lg px-3 py-2 text-base sm:text-sm text-ink font-mono focus:outline-none focus:border-primary"
                  />
                </div>

                <div className="grid grid-cols-1 sm:grid-cols-2 gap-3">
                  <div>
                    <label className="block text-xs font-medium text-muted mb-1">Git Branch</label>
                    <input
                      type="text"
                      value={githubBranch}
                      onChange={(e) => setGithubBranch(e.target.value)}
                      placeholder="main"
                      className="w-full bg-surface-soft border border-hairline rounded-lg px-3 py-2 text-base sm:text-sm text-ink font-mono focus:outline-none focus:border-primary"
                    />
                  </div>
                  <div>
                    <label className="block text-xs font-medium text-muted mb-1">
                      App Name (optional)
                    </label>
                    <input
                      type="text"
                      value={name}
                      onChange={(e) => setName(e.target.value)}
                      placeholder="Derived from repo"
                      className="w-full bg-surface-soft border border-hairline rounded-lg px-3 py-2 text-base sm:text-sm text-ink focus:outline-none focus:border-primary"
                    />
                  </div>
                </div>

                <div className="space-y-2 pt-1">
                  <label className="flex items-center gap-2 text-xs text-body cursor-pointer select-none">
                    <input
                      type="checkbox"
                      checked={testing}
                      onChange={(e) => setTesting(e.target.checked)}
                      className="rounded border-hairline text-primary focus:ring-0"
                    />
                    <span>Target repository with test- prefix in default org</span>
                  </label>
                  <FreshDialogLaunchOptions
                    scope="repo"
                    values={optionValues}
                    backend={backend}
                    onChange={setOptionValues}
                  />
                </div>
              </div>
            ) : (
              <div>
                <label className="block text-xs font-medium text-muted mb-1">
                  Sandbox App Name (--name) <span className="text-error">*</span>
                </label>
                <input
                  type="text"
                  value={name}
                  onChange={(e) => setName(e.target.value)}
                  placeholder="e.g. dev-sandbox"
                  className="w-full bg-surface-soft border border-hairline rounded-lg px-3 py-2 text-base sm:text-sm text-ink focus:outline-none focus:border-primary"
                />
                <p className="text-[11px] text-muted mt-1">
                  Initializes clean environment with empty git repository at /root/&lt;name&gt;
                </p>
              </div>
            )}

            <FreshDialogLaunchOptions
              scope="all"
              values={optionValues}
              backend={backend}
              onChange={setOptionValues}
            />

            {!openShell && t3Connect.status === "signed_in" && (
              <label className="flex items-start gap-2 rounded-lg border border-hairline bg-surface-soft px-3 py-2.5 text-xs text-body">
                <input type="checkbox" checked={t3ConnectRequested} onChange={(event) => setT3ConnectChoice(event.currentTarget.checked)} />
                <span><span className="font-medium text-ink">Link to T3 Connect</span><span className="block text-muted">Request an account link when this sandbox starts.</span></span>
              </label>
            )}

            <BlockedNotice featureId="central-config-store" />

            <LaunchSignInPreview
              view={signInView}
              choices={activeSignInChoices}
              issues={signInIssues}
              disabled={submitting}
              onChoose={(provider, choice) => {
                setSignInChoices((current) => ({ ...current, [provider]: choice }));
                setSignInIssues((current) => ({ ...current, [provider]: undefined }));
              }}
              onRefresh={() => void signInObserver.load()}
            />

            {(logs.length > 0 || submitting) && (
              <div className="space-y-1.5 pt-1">
                <div className="flex items-center justify-between text-xs text-muted">
                  <span className="flex items-center gap-1.5 font-medium">
                    {submitting && <Loader2 className="w-3.5 h-3.5 animate-spin text-primary" />}
                    <span>Launch Progress &amp; Logs</span>
                  </span>
                  {logs.length > 0 && (
                    <button
                      type="button"
                      onClick={async () => {
                        await copyToClipboard(logs.join("\n"));
                        onToast("Launch logs copied!");
                      }}
                      className="text-xs text-primary hover:text-primary-active font-medium"
                    >
                      Copy Logs
                    </button>
                  )}
                </div>
                <div
                  id="fresh-launch-log-box"
                  ref={logBoxRef}
                  onScroll={() => {
                    const box = logBoxRef.current;
                    if (!box) return;
                    logPinnedRef.current = box.scrollHeight - box.scrollTop - box.clientHeight < 40;
                  }}
                  className="bg-surface-dark text-on-dark rounded-lg p-3 font-mono text-xs h-36 overflow-y-auto border border-surface-dark-elevated space-y-1 select-text break-words"
                >
                  {logs.map((line, idx) => (
                    <div
                      key={idx}
                      className={
                        line.includes("❌") || line.toLowerCase().includes("error")
                          ? "text-error font-semibold"
                          : line.includes("✓") || line.includes("✨")
                            ? "text-success"
                            : "text-on-dark"
                      }
                    >
                      {line}
                    </div>
                  ))}
                  {submitting && (
                    <div
                      className={`text-[11px] ${
                        reconnecting ? "text-warning" : "text-accent-amber animate-pulse"
                      }`}
                    >
                      {reconnecting
                        ? LAUNCH_RECONNECTING_MESSAGE
                        : cancelling
                          ? "Cancelling and cleaning up…"
                          : "Provisioning sandbox in background..."}
                    </div>
                  )}
                  {cancelled && !submitting && (
                    <div className="text-warning text-[11px]">Cancelled</div>
                  )}
                </div>
              </div>
            )}
          </fieldset>
        </div>

        <BlockedNotice featureId="launch-sandbox" className="pt-2" />

        {usageOverLimit && recordedUsage && (
          <div className="flex flex-col gap-2 border-t border-hairline pt-3 sm:flex-row sm:items-center sm:justify-between">
            <p className="text-xs text-warning">Recorded Usage for {profile}: {formatUsdCost(recordedUsage.metered_cost_usd)}</p>
            <label className="flex items-center gap-2 text-xs text-body cursor-pointer select-none">
              <input
                type="checkbox"
                checked={acceptedUsage}
                disabled={submitting}
                onChange={(event) => setAcceptedProfile(event.currentTarget.checked ? profile : null)}
                className="rounded border-hairline text-primary focus:ring-0"
              />
              <span>I accept usage over $25 for this profile</span>
            </label>
          </div>
        )}

        <div className="flex flex-col-reverse sm:flex-row sm:items-center justify-end gap-2 sm:gap-3 pt-3 sm:pt-4 border-t border-hairline flex-shrink-0">
          {nonModalBackend && submitting ? (
            <button
              type="button"
              disabled={cancelling}
              onClick={() => void handleCancelLaunch()}
              className="w-full sm:w-auto px-4 py-2.5 sm:py-2 rounded-lg bg-surface-soft hover:bg-surface-card border border-hairline text-sm text-ink disabled:opacity-50"
            >
              {cancelling ? "Cancelling…" : "Cancel Launch"}
            </button>
          ) : (
            <button
              type="button"
              disabled={submitting}
              onClick={onClose}
              className="w-full sm:w-auto px-4 py-2.5 sm:py-2 rounded-lg bg-surface-soft hover:bg-surface-card border border-hairline text-sm text-ink disabled:opacity-50"
            >
              {cancelled ? "Close" : "Cancel"}
            </button>
          )}
          <button
            type="button"
            disabled={!canLaunch}
            onClick={() => void handleLaunch()}
            className="w-full sm:w-auto inline-flex items-center justify-center px-4 py-2.5 sm:py-2 rounded-lg bg-primary hover:bg-primary-active text-sm font-medium text-on-primary shadow-sm disabled:opacity-50"
          >
            {submitting && <Loader2 className="w-4 h-4 mr-2 animate-spin" />}
            <span>Launch Sandbox</span>
          </button>
        </div>
      </div>
    </div>
  );
}
