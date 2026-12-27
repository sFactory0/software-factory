"use client";

import { createContext, useCallback, useContext, useEffect, useState, type ReactNode } from "react";
import type { QuotaPolicy } from "@dashboard/types";
import { canonicalEqual, type AgentConfigApplyResult } from "@/lib/agent-config";
import { useFactorySettings, useHostConfig } from "@/hooks/use-dashboard";
import { loadQuotaPolicy, policiesEqual } from "@/lib/quota-policy";
import type { SettingsSectionId } from "./sections";

export interface GeneralDraft {
  writingModel?: string;
  writingEffort?: string;
  defaultRepo?: string;
}

export interface PromptsDraft {
  issueImprovement?: string;
}

export interface PromptsSpecBaseline {
  issueImprovementPrompt: string;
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

export interface OrchestrationDraftState {
  draft: Record<string, Record<string, unknown>> | null;
  baseline: Record<string, Record<string, unknown>> | null;
  writingBase: string | null;
}

/**
 * The Orchestration drafts after the server reports its spec. Clean sections, and sections named for replacement,
 * follow the server; a dirty section keeps the draft. A dirty models draft keeps the built-in writing catalog hash it
 * was made against, so a later whole-catalog save is checked against that base (ADR 0235 decision 2).
 */
export function mergeOrchestrationServer(
  prev: OrchestrationDraftState,
  serverDoc: Record<string, Record<string, unknown>>,
  replaceSections: string[],
  serverWritingBase: string | null,
): OrchestrationDraftState {
  const nextBaseline = clone(serverDoc);
  if (!prev.draft || !prev.baseline) {
    return { draft: clone(serverDoc), baseline: nextBaseline, writingBase: serverWritingBase };
  }
  const replaceSet = new Set(replaceSections);
  const mergedDraft: Record<string, Record<string, unknown>> = {};
  for (const [name, serverSection] of Object.entries(nextBaseline)) {
    const prevDirty = !canonicalEqual(prev.draft[name], prev.baseline[name]);
    mergedDraft[name] = replaceSet.has(name) || !prevDirty ? clone(serverSection) : prev.draft[name];
  }
  const keepsModelsDraft = !replaceSet.has("models") && !canonicalEqual(prev.draft.models, prev.baseline.models);
  return { draft: mergedDraft, baseline: nextBaseline, writingBase: keepsModelsDraft ? prev.writingBase : serverWritingBase };
}

/** The standalone Orchestration document and the built-in writing catalog hash it was loaded against. */
export interface OrchestrationStandaloneState {
  document: Record<string, Record<string, unknown>>;
  writingBase: string | null;
}

/**
 * The Orchestration spec after a load when no settings drafts are mounted. Each load replaces the document and its catalog
 * hash together, so a later whole-catalog save is checked against the base its edits were made against. Replacing only the
 * base would send edits made against the old catalog with the new base and skip that guard (ADR 0235 decision 2, #985).
 */
export function standaloneOrchestrationFromServer(
  serverDoc: Record<string, Record<string, unknown>>,
  serverWritingBase: string | null,
): OrchestrationStandaloneState {
  return { document: clone(serverDoc), writingBase: serverWritingBase };
}

export interface OrchestrationYamlDraftState {
  draft: string | null;
  baseline: string | null;
  /** The writing_base_hash the raw text was read with, kept with the text it describes. */
  writingBase: string | null;
}

export interface SettingsDirtySource {
  writing_model?: string;
  writing_effort?: string | null;
  default_repository?: string | null;
  issue_improvement_prompt?: string;
}

/** Dirty flags for the sections whose drafts live in the settings drafts store. */
export function draftSectionDirty({
  settings,
  specWritingModel,
  specWritingEffort,
  specPrompts,
  general,
  prompts,
  orchestrationDirtySections,
  orchestrationYamlDirty,
}: {
  settings?: SettingsDirtySource | null;
  specWritingModel: string | null;
  specWritingEffort: string | null;
  specPrompts: PromptsSpecBaseline | null;
  general: GeneralDraft;
  prompts: PromptsDraft;
  orchestrationDirtySections: Record<string, boolean>;
  orchestrationYamlDirty: boolean;
}): Record<"general" | "prompts" | "orchestration" | "opencode", boolean> {
  const baselineWritingModel = specWritingModel ?? settings?.writing_model ?? "";
  const baselineWritingEffort = specWritingEffort ?? settings?.writing_effort ?? "";
  // General owns the Writing Model catalog table, so its draft (stored on the spec document) counts as General dirty.
  const generalDirty =
    (!!specWritingModel || !!settings) &&
    ((general.writingModel !== undefined && general.writingModel !== baselineWritingModel) ||
      (general.writingEffort !== undefined && general.writingEffort !== baselineWritingEffort) ||
      (!!settings &&
        general.defaultRepo !== undefined &&
        general.defaultRepo !== (settings.default_repository ?? "")) ||
      Boolean(orchestrationDirtySections.models));

  const baselineIssueImprovement = specPrompts?.issueImprovementPrompt ?? settings?.issue_improvement_prompt ?? "";
  const promptsDirty =
    (!!specPrompts || !!settings) &&
    prompts.issueImprovement !== undefined &&
    prompts.issueImprovement !== baselineIssueImprovement;

  return {
    general: generalDirty,
    prompts: promptsDirty,
    // Orchestration now edits only T3 structured controls and the whole-spec raw YAML editor.
    orchestration: Boolean(orchestrationDirtySections.t3) || orchestrationYamlDirty,
    opencode: Boolean(orchestrationDirtySections.opencode),
  };
}

/**
 * The raw YAML draft after the server reports its spec. A clean draft follows the server's text and the base it was read
 * with; a dirty draft keeps both, so a raw save is checked against the base its own text was edited against (ADR 0235
 * decision 2). The models draft's base is separate: it can move to the server's base while the raw text stays dirty.
 */
export function mergeOrchestrationYamlServer(
  prev: OrchestrationYamlDraftState,
  serverYaml: string,
  serverWritingBase: string | null,
  force = false,
): OrchestrationYamlDraftState {
  const wasDirty = prev.draft !== null && prev.baseline !== null && prev.draft !== prev.baseline;
  const followsServer = force || !wasDirty;
  return {
    draft: followsServer ? serverYaml : prev.draft,
    baseline: serverYaml,
    writingBase: followsServer ? serverWritingBase : prev.writingBase,
  };
}

export interface SettingsDraftsValue {
  orchestration: Record<string, Record<string, unknown>> | null;
  orchestrationBaseline: Record<string, Record<string, unknown>> | null;
  orchestrationDirtySections: Record<string, boolean>;
  orchestrationDirty: boolean;
  /** The writing_base_hash the dirty models draft was made against; a whole-catalog save sends it (ADR 0235 decision 2). */
  orchestrationWritingBase: string | null;
  /** The writing_base_hash the raw YAML draft was read with. A raw save and validation send it, never the models base. */
  orchestrationYamlWritingBase: string | null;
  setOrchestration: (value: Record<string, Record<string, unknown>> | null) => void;
  syncOrchestrationServer: (
    serverDoc: Record<string, Record<string, unknown>>,
    replaceSections: string[],
    serverWritingBase: string | null,
  ) => void;
  orchestrationYaml: string | null;
  orchestrationYamlDirty: boolean;
  setOrchestrationYaml: (value: string | null) => void;
  syncOrchestrationYamlServer: (serverYaml: string, serverWritingBase: string | null, force?: boolean) => void;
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

/** Preserves unsaved edits across section switches inside Factory Settings and tracks per-section dirty state. */
export function SettingsDraftsProvider({ children }: { children: ReactNode }) {
  const { settings } = useFactorySettings();
  const hostConfig = useHostConfig();

  const [general, setGeneralState] = useState<GeneralDraft>({});
  const [orchestrationState, setOrchestrationState] = useState<{
    draft: Record<string, Record<string, unknown>> | null;
    baseline: Record<string, Record<string, unknown>> | null;
    writingBase: string | null;
  }>({ draft: null, baseline: null, writingBase: null });
  const [orchestrationYamlState, setOrchestrationYamlState] = useState<OrchestrationYamlDraftState>({
    draft: null,
    baseline: null,
    writingBase: null,
  });
  const [specWritingModel, setSpecWritingModel] = useState<string | null>(null);
  const [specWritingEffort, setSpecWritingEffort] = useState<string | null>(null);
  const [specPrompts, setSpecPrompts] = useState<PromptsSpecBaseline | null>(null);
  const [applyResults, setApplyResults] = useState<AgentConfigApplyResult[] | null>(null);
  const [prompts, setPromptsState] = useState<PromptsDraft>({});
  const [hostValues, setHostValues] = useState<Record<string, string>>({});
  const [secretValues, setSecretValues] = useState<Record<string, string>>({});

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
    (serverDoc: Record<string, Record<string, unknown>>, replaceSections: string[], serverWritingBase: string | null) => {
      setOrchestrationState((prev) => mergeOrchestrationServer(prev, serverDoc, replaceSections, serverWritingBase));
    },
    [],
  );

  const syncOrchestrationYamlServer = useCallback(
    (serverYaml: string, serverWritingBase: string | null, force = false) => {
      setOrchestrationYamlState((prev) => mergeOrchestrationYamlServer(prev, serverYaml, serverWritingBase, force));
    },
    [],
  );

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

  const orchestrationDirtySections: Record<string, boolean> = {};
  if (orchestrationState.baseline && orchestrationState.draft) {
    for (const [name, baselineSection] of Object.entries(orchestrationState.baseline)) {
      orchestrationDirtySections[name] = !canonicalEqual(orchestrationState.draft[name], baselineSection);
    }
  }

  const hostFieldDirty = (key: string) => {
    if (!(key in hostValues)) return false;
    const saved = hostConfig.item(key)?.value ?? "";
    return hostValues[key].trim() !== "" && hostValues[key].trim() !== saved;
  };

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
  const quotaDirty = !!quotaSaved && !!quotaDraft && !policiesEqual(quotaDraft, quotaSaved);
  const sectionDirty = draftSectionDirty({
    settings,
    specWritingModel,
    specWritingEffort,
    specPrompts,
    general,
    prompts,
    orchestrationDirtySections,
    orchestrationYamlDirty,
  });

  const value: SettingsDraftsValue = {
    orchestration: orchestrationState.draft,
    orchestrationBaseline: orchestrationState.baseline,
    orchestrationDirtySections,
    orchestrationDirty: sectionDirty.orchestration,
    orchestrationWritingBase: orchestrationState.writingBase,
    orchestrationYamlWritingBase: orchestrationYamlState.writingBase,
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
      general: sectionDirty.general,
      orchestration: sectionDirty.orchestration,
      opencode: sectionDirty.opencode,
      prompts: sectionDirty.prompts,
      "host-defaults": hostDefaultsDirty,
      "factory-test-user": factoryTestUserDirty,
      connections: connectionsDirty,
      devices: false,
      providers: false,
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
