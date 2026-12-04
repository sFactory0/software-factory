"use client";

import { createContext, useContext, useEffect, useState, type ReactNode } from "react";
import type { ApplyWritingModelResult, FallbackPolicy, QuotaPolicy } from "@dashboard/types";
import { useFactorySettings, useHostConfig, useModelFallback } from "@/hooks/use-dashboard";
import { loadQuotaPolicy, policiesEqual } from "@/lib/quota-policy";
import type { SettingsSectionId } from "./sections";

export interface GeneralDraft {
  writingModel?: string;
  defaultRepo?: string;
}

export interface PromptsDraft {
  workOnIssues?: string;
  issueImprovement?: string;
}

export interface QuotaDraftState {
  saved: QuotaPolicy | null;
  draft: QuotaPolicy | null;
  loadError: string;
  notice: string;
  reload: () => void;
  setDraft: (next: QuotaPolicy | null) => void;
  setSaved: (next: QuotaPolicy) => void;
  setNotice: (next: string) => void;
}

export interface ModelFallbackDraftState {
  draft: FallbackPolicy | null;
  sandbox: string;
  notice: boolean;
  setDraft: (next: FallbackPolicy | null) => void;
  setSandbox: (next: string) => void;
  setNotice: (next: boolean) => void;
}

export interface SettingsDraftsValue {
  general: GeneralDraft;
  setGeneral: (patch: GeneralDraft) => void;
  clearGeneral: () => void;
  applyResults: ApplyWritingModelResult[] | null;
  setApplyResults: (results: ApplyWritingModelResult[] | null) => void;
  prompts: PromptsDraft;
  setPrompts: (patch: PromptsDraft) => void;
  clearPrompts: () => void;
  hostValues: Record<string, string>;
  setHostValue: (key: string, value: string | null) => void;
  secretValues: Record<string, string>;
  setSecretValue: (key: string, value: string) => void;
  modelFallback: ModelFallbackDraftState;
  quota: QuotaDraftState;
  dirtySections: Record<SettingsSectionId, boolean>;
}

const SettingsDraftsContext = createContext<SettingsDraftsValue | null>(null);

const HOST_DEFAULTS_KEYS = new Set(["git_name", "git_email", "timezone", "ssh_public_key"]);
const CONNECTION_TEXT_KEYS = new Set(["gh_org_name", "tunnel_domain", "resource_plane_domain"]);
const CONNECTION_SECRET_KEYS = new Set([
  "gh_token",
  "tunnel_token",
  "age_private_key",
  "staging_age_private_key",
  "resource_plane_admin_token",
]);

export function fallbackPoliciesEqual(a: FallbackPolicy, b: FallbackPolicy): boolean {
  return JSON.stringify(a) === JSON.stringify(b);
}

/** Preserves unsaved edits across section switches inside Factory Settings and tracks per-section dirty state. */
export function SettingsDraftsProvider({ children }: { children: ReactNode }) {
  const { settings } = useFactorySettings();
  const hostConfig = useHostConfig();
  const fallback = useModelFallback();

  const [general, setGeneralState] = useState<GeneralDraft>({});
  const [applyResults, setApplyResults] = useState<ApplyWritingModelResult[] | null>(null);
  const [prompts, setPromptsState] = useState<PromptsDraft>({});
  const [hostValues, setHostValues] = useState<Record<string, string>>({});
  const [secretValues, setSecretValues] = useState<Record<string, string>>({});
  const [modelFallbackDraft, setModelFallbackDraft] = useState<FallbackPolicy | null>(null);
  const [modelFallbackSandbox, setModelFallbackSandbox] = useState("");
  const [modelFallbackNotice, setModelFallbackNotice] = useState(false);

  const [quotaSaved, setQuotaSaved] = useState<QuotaPolicy | null>(null);
  const [quotaDraft, setQuotaDraft] = useState<QuotaPolicy | null>(null);
  const [quotaError, setQuotaError] = useState("");
  const [quotaAttempt, setQuotaAttempt] = useState(0);
  const [quotaNotice, setQuotaNotice] = useState("");

  useEffect(() => {
    let live = true;
    loadQuotaPolicy().then(
      (policy) => {
        if (live) {
          setQuotaSaved(policy);
          setQuotaError("");
        }
      },
      (err) => {
        if (live) {
          setQuotaError(err instanceof Error ? err.message : "Quota Refresher settings are unavailable.");
        }
      },
    );
    return () => {
      live = false;
    };
  }, [quotaAttempt]);

  const setGeneral = (patch: GeneralDraft) => setGeneralState((prev) => ({ ...prev, ...patch }));
  const clearGeneral = () => setGeneralState({});
  const setPrompts = (patch: PromptsDraft) => setPromptsState((prev) => ({ ...prev, ...patch }));
  const clearPrompts = () => setPromptsState({});

  const setHostValue = (key: string, value: string | null) =>
    setHostValues((prev) => {
      if (value === null) {
        if (!(key in prev)) return prev;
        const next = { ...prev };
        delete next[key];
        return next;
      }
      return { ...prev, [key]: value };
    });

  const setSecretValue = (key: string, value: string) =>
    setSecretValues((prev) => {
      if (!value) {
        if (!(key in prev)) return prev;
        const next = { ...prev };
        delete next[key];
        return next;
      }
      return { ...prev, [key]: value };
    });

  const generalDirty =
    !!settings &&
    ((general.writingModel !== undefined && general.writingModel !== settings.writing_model) ||
      (general.defaultRepo !== undefined && general.defaultRepo !== (settings.default_repository ?? "")));

  const promptsDirty =
    !!settings &&
    ((prompts.workOnIssues !== undefined && prompts.workOnIssues !== (settings.work_on_issues_template ?? "")) ||
      (prompts.issueImprovement !== undefined &&
        prompts.issueImprovement !== (settings.issue_improvement_prompt ?? "")));

  const hostFieldDirty = (key: string) => {
    if (!(key in hostValues)) return false;
    const saved = hostConfig.item(key)?.value ?? "";
    return hostValues[key].trim() !== "" && hostValues[key].trim() !== saved;
  };

  const hostDefaultsDirty = [...HOST_DEFAULTS_KEYS].some(hostFieldDirty);
  const connectionsDirty =
    [...CONNECTION_TEXT_KEYS].some(hostFieldDirty) ||
    [...CONNECTION_SECRET_KEYS].some((key) => (secretValues[key] ?? "").trim() !== "");
  const modelFallbackDirty =
    !!fallback.policy && !!modelFallbackDraft && !fallbackPoliciesEqual(modelFallbackDraft, fallback.policy);
  const quotaDirty = !!quotaSaved && !!quotaDraft && !policiesEqual(quotaDraft, quotaSaved);

  const value: SettingsDraftsValue = {
    general,
    setGeneral,
    clearGeneral,
    applyResults,
    setApplyResults,
    prompts,
    setPrompts,
    clearPrompts,
    hostValues,
    setHostValue,
    secretValues,
    setSecretValue,
    modelFallback: {
      draft: modelFallbackDraft,
      sandbox: modelFallbackSandbox,
      notice: modelFallbackNotice,
      setDraft: setModelFallbackDraft,
      setSandbox: setModelFallbackSandbox,
      setNotice: setModelFallbackNotice,
    },
    quota: {
      saved: quotaSaved,
      draft: quotaDraft,
      loadError: quotaError,
      notice: quotaNotice,
      reload: () => {
        setQuotaError("");
        setQuotaAttempt((n) => n + 1);
      },
      setDraft: setQuotaDraft,
      setSaved: setQuotaSaved,
      setNotice: setQuotaNotice,
    },
    dirtySections: {
      general: generalDirty,
      prompts: promptsDirty,
      "host-defaults": hostDefaultsDirty,
      connections: connectionsDirty,
      "model-fallback": modelFallbackDirty,
      "quota-refresher": quotaDirty,
      "backup-transfer": false,
    },
  };

  return <SettingsDraftsContext.Provider value={value}>{children}</SettingsDraftsContext.Provider>;
}

/** Optional access so section components work both inside SettingsView and standalone in unit tests. */
export function useOptionalSettingsDrafts(): SettingsDraftsValue | null {
  return useContext(SettingsDraftsContext);
}
