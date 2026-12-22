"use client";

import { createContext, useCallback, useContext, useEffect, useState, type ReactNode } from "react";
import type { FallbackPolicy, QuotaPolicy } from "@dashboard/types";
import { canonicalEqual, type AgentConfigApplyResult } from "@/lib/agent-config";
import { useFactorySettings, useHostConfig, useModelFallback } from "@/hooks/use-dashboard";
import { loadQuotaPolicy, policiesEqual } from "@/lib/quota-policy";
import type { SettingsSectionId } from "./sections";

export interface GeneralDraft {
  writingModel?: string;
  writingEffort?: string;
  defaultRepo?: string;
}

export interface PromptsDraft {
  workOnIssues?: string;
  issueImprovement?: string;
}

export interface PromptsSpecBaseline {
  workOnIssuesTemplate: string;
  issueImprovementPrompt: string;
  workOnIssuesDefault: string;
  issueImprovementDefault: string;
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
  orchestration: Record<string, Record<string, unknown>> | null;
  orchestrationBaseline: Record<string, Record<string, unknown>> | null;
  orchestrationDirtySections: Record<string, boolean>;
  orchestrationDirty: boolean;
  setOrchestration: (value: Record<string, Record<string, unknown>> | null) => void;
  syncOrchestrationServer: (
    serverDoc: Record<string, Record<string, unknown>>,
    replaceSections?: string[],
  ) => void;
  orchestrationYaml: string | null;
  orchestrationYamlDirty: boolean;
  setOrchestrationYaml: (value: string | null) => void;
  syncOrchestrationYamlServer: (serverYaml: string, force?: boolean) => void;
  specWritingModel: string | null;
  setSpecWritingModel: (writingModel: string | null) => void;
  specWritingEffort: string | null;
  setSpecWritingEffort: (writingEffort: string | null) => void;
  specPrompts: PromptsSpecBaseline | null;
  setSpecPrompts: (baseline: PromptsSpecBaseline | null) => void;
  general: GeneralDraft;
  setGeneral: (patch: GeneralDraft) => void;
  clearGeneral: () => void;
  applyResults: AgentConfigApplyResult[] | null;
  setApplyResults: (results: AgentConfigApplyResult[] | null) => void;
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
const FACTORY_TEST_USER_TEXT_KEYS = new Set(["factory_test_user_email", "factory_test_user_name"]);
const CONNECTION_TEXT_KEYS = new Set([
  "github_app_id",
  "github_app_installation_id",
  "tunnel_domain",
  "resource_plane_domain",
]);
const CONNECTION_SECRET_KEYS = new Set([
  "github_app_private_key",
  "tunnel_token",
  "age_private_key",
  "staging_age_private_key",
  "resource_plane_admin_token",
]);

const clone = <T,>(value: T): T => JSON.parse(JSON.stringify(value)) as T;

export function fallbackPoliciesEqual(a: FallbackPolicy, b: FallbackPolicy): boolean {
  return JSON.stringify(a) === JSON.stringify(b);
}

/** Preserves unsaved edits across section switches inside Factory Settings and tracks per-section dirty state. */
export function SettingsDraftsProvider({ children }: { children: ReactNode }) {
  const { settings } = useFactorySettings();
  const hostConfig = useHostConfig();
  const fallback = useModelFallback();

  const [general, setGeneralState] = useState<GeneralDraft>({});
  const [orchestrationState, setOrchestrationState] = useState<{
    draft: Record<string, Record<string, unknown>> | null;
    baseline: Record<string, Record<string, unknown>> | null;
  }>({ draft: null, baseline: null });
  const [orchestrationYamlState, setOrchestrationYamlState] = useState<{
    draft: string | null;
    baseline: string | null;
  }>({ draft: null, baseline: null });
  const [specWritingModel, setSpecWritingModel] = useState<string | null>(null);
  const [specWritingEffort, setSpecWritingEffort] = useState<string | null>(null);
  const [specPrompts, setSpecPrompts] = useState<PromptsSpecBaseline | null>(null);
  const [applyResults, setApplyResults] = useState<AgentConfigApplyResult[] | null>(null);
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

  const syncOrchestrationServer = useCallback(
    (serverDoc: Record<string, Record<string, unknown>>, replaceSections: string[] = []) => {
      const replaceSet = new Set(replaceSections);
      setOrchestrationState((prev) => {
        const nextBaseline = clone(serverDoc);
        if (!prev.draft || !prev.baseline) {
          return { draft: clone(serverDoc), baseline: nextBaseline };
        }
        const mergedDraft: Record<string, Record<string, unknown>> = {};
        for (const [name, serverSection] of Object.entries(nextBaseline)) {
          const prevDirty = !canonicalEqual(prev.draft[name], prev.baseline[name]);
          mergedDraft[name] = replaceSet.has(name) || !prevDirty
            ? clone(serverSection)
            : prev.draft[name];
        }
        return { draft: mergedDraft, baseline: nextBaseline };
      });
    },
    [],
  );

  const syncOrchestrationYamlServer = useCallback((serverYaml: string, force = false) => {
    setOrchestrationYamlState((prev) => {
      const wasDirty = prev.draft !== null && prev.baseline !== null && prev.draft !== prev.baseline;
      return {
        draft: force || !wasDirty ? serverYaml : prev.draft,
        baseline: serverYaml,
      };
    });
  }, []);

  const setOrchestration = useCallback((next: Record<string, Record<string, unknown>> | null) => {
    setOrchestrationState((prev) => ({ ...prev, draft: next }));
  }, []);

  const setOrchestrationYaml = useCallback((next: string | null) => {
    setOrchestrationYamlState((prev) => ({ ...prev, draft: next }));
  }, []);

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

  const baselineWritingModel = specWritingModel ?? settings?.writing_model ?? "";
  const baselineWritingEffort = specWritingEffort ?? settings?.writing_effort ?? "";
  const generalDirty =
    (!!specWritingModel || !!settings) &&
    ((general.writingModel !== undefined && general.writingModel !== baselineWritingModel) ||
      (general.writingEffort !== undefined && general.writingEffort !== baselineWritingEffort) ||
      (!!settings &&
        general.defaultRepo !== undefined &&
        general.defaultRepo !== (settings.default_repository ?? "")));

  const baselineWorkOnIssues = specPrompts?.workOnIssuesTemplate ?? settings?.work_on_issues_template ?? "";
  const baselineIssueImprovement = specPrompts?.issueImprovementPrompt ?? settings?.issue_improvement_prompt ?? "";
  const promptsDirty =
    (!!specPrompts || !!settings) &&
    ((prompts.workOnIssues !== undefined && prompts.workOnIssues !== baselineWorkOnIssues) ||
      (prompts.issueImprovement !== undefined &&
        prompts.issueImprovement !== baselineIssueImprovement));

  const hostFieldDirty = (key: string) => {
    if (!(key in hostValues)) return false;
    const saved = hostConfig.item(key)?.value ?? "";
    return hostValues[key].trim() !== "" && hostValues[key].trim() !== saved;
  };

  const orchestrationDirtySections: Record<string, boolean> = {};
  if (orchestrationState.baseline && orchestrationState.draft) {
    for (const [name, baselineSection] of Object.entries(orchestrationState.baseline)) {
      orchestrationDirtySections[name] = !canonicalEqual(orchestrationState.draft[name], baselineSection);
    }
  }
  const orchestrationStructuredDirty = Object.values(orchestrationDirtySections).some(Boolean);
  const orchestrationYamlDirty =
    orchestrationYamlState.draft !== null &&
    orchestrationYamlState.baseline !== null &&
    orchestrationYamlState.draft !== orchestrationYamlState.baseline;

  const hostDefaultsDirty = [...HOST_DEFAULTS_KEYS].some(hostFieldDirty);
  const factoryTestUserDirty =
    [...FACTORY_TEST_USER_TEXT_KEYS].some(hostFieldDirty) || (secretValues.factory_test_user_password ?? "").trim() !== "";
  const connectionsDirty =
    [...CONNECTION_TEXT_KEYS].some(hostFieldDirty) ||
    [...CONNECTION_SECRET_KEYS].some((key) => (secretValues[key] ?? "").trim() !== "");
  const modelFallbackDirty =
    !!fallback.policy && !!modelFallbackDraft && !fallbackPoliciesEqual(modelFallbackDraft, fallback.policy);
  const quotaDirty = !!quotaSaved && !!quotaDraft && !policiesEqual(quotaDraft, quotaSaved);

  const value: SettingsDraftsValue = {
    orchestration: orchestrationState.draft,
    orchestrationBaseline: orchestrationState.baseline,
    orchestrationDirtySections,
    orchestrationDirty: orchestrationStructuredDirty,
    setOrchestration,
    syncOrchestrationServer,
    orchestrationYaml: orchestrationYamlState.draft,
    orchestrationYamlDirty,
    setOrchestrationYaml,
    syncOrchestrationYamlServer,
    specWritingModel,
    setSpecWritingModel,
    specWritingEffort,
    setSpecWritingEffort,
    specPrompts,
    setSpecPrompts,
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
      orchestration: orchestrationStructuredDirty || orchestrationYamlDirty,
      prompts: promptsDirty,
      "host-defaults": hostDefaultsDirty,
      "factory-test-user": factoryTestUserDirty,
      connections: connectionsDirty,
      devices: false,
      providers: false,
      "model-fallback": modelFallbackDirty,
      "quota-refresher": quotaDirty,
      deployment: false,
      "backup-transfer": false,
    },
  };

  return <SettingsDraftsContext.Provider value={value}>{children}</SettingsDraftsContext.Provider>;
}

/** Optional access so section components work both inside SettingsView and standalone in unit tests. */
export function useOptionalSettingsDrafts(): SettingsDraftsValue | null {
  return useContext(SettingsDraftsContext);
}
