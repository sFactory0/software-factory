"use client";
import { useEffect, useState } from "react";
import type { FallbackPolicy } from "@dashboard/types";
import { useInventory, useModelFallback } from "@/hooks/use-dashboard";
import { SettingsSection } from "./section-nav";
import { settingsGroupLabel, settingsSectionMeta } from "./sections";
import { fallbackPoliciesEqual, useOptionalSettingsDrafts } from "./settings-drafts";
import { modelChoices, SequenceEditor } from "@/components/model-fallback/sequence-editor";

export const MODEL_FALLBACK_SECTION_ID = "settings-model-fallback";

/** Model Fallback defaults (ADR 0146, ADR 0145): preserves unsaved edits via SettingsDraftsProvider. */
export function ModelFallbackSection() {
  const fallback = useModelFallback();
  const { loadPolicy } = fallback;
  const { sandboxes } = useInventory();
  const shared = useOptionalSettingsDrafts()?.modelFallback ?? null;
  const [localDraft, setLocalDraft] = useState<FallbackPolicy | null>(null);
  const [localSandbox, setLocalSandbox] = useState("");
  const [localNotice, setLocalNotice] = useState(false);

  const draft = shared ? shared.draft : localDraft;
  const sandbox = shared ? shared.sandbox : localSandbox;
  const saved = shared ? shared.notice : localNotice;
  const setDraft = shared ? shared.setDraft : setLocalDraft;
  const setSandbox = shared ? shared.setSandbox : setLocalSandbox;
  const setSaved = shared ? shared.setNotice : setLocalNotice;

  useEffect(() => { void loadPolicy(); }, [loadPolicy]);
  const value = draft ?? fallback.policy;
  const dirty = !!fallback.policy && !!draft && !fallbackPoliciesEqual(draft, fallback.policy);
  const providers = fallback.discovery?.sandbox_id === sandbox ? fallback.discovery.providers : [];
  const choices = modelChoices(providers);
  const meta = settingsSectionMeta("model-fallback");

  return (
    <SettingsSection
      id={MODEL_FALLBACK_SECTION_ID}
      title={meta.label}
      groupLabel={settingsGroupLabel(meta.group)}
      description={meta.description}
    >
      <div className="rounded-2xl bg-surface-soft border border-hairline p-4 sm:p-6 shadow-sm space-y-4">
        {fallback.error && <p role="alert" className="text-error text-xs sm:text-sm break-words">{fallback.error}</p>}
        {!value ? (
          <p className="text-sm text-muted">Loading fallback settings…</p>
        ) : (
          <>
            <label className="flex min-h-[44px] items-center gap-2 text-sm text-ink">
              <input
                type="checkbox"
                checked={value.enabled}
                onChange={(e) => { setDraft({ ...value, enabled: e.target.checked }); setSaved(false); }}
                className="h-4 w-4"
              />
              Enable Factory defaults for new enrollments
            </label>
            <label className="flex flex-wrap gap-2 items-center text-sm text-ink">
              Load model choices from sandbox
              <select
                className="rounded-lg border border-hairline bg-canvas px-3 py-2.5 sm:py-2 text-base sm:text-sm text-ink max-w-full"
                value={sandbox}
                onChange={(e) => {
                  setSandbox(e.target.value);
                  if (e.target.value) void fallback.discover(e.target.value);
                }}
              >
                <option value="">Select a running T3 sandbox</option>
                {sandboxes.filter((s) => s.running && s.features?.t3).map((s) => (
                  <option key={s.id} value={s.id}>{s.name || s.id}</option>
                ))}
              </select>
            </label>
            {value.rules.map((rule, index) => (
              <div key={index} className="rounded-xl border border-hairline p-3 space-y-3">
                <div className="flex flex-wrap gap-2 items-center">
                  <span className="text-xs text-muted">Starting model</span>
                  <select
                    className="rounded-lg border border-hairline bg-canvas px-3 py-2.5 sm:py-2 text-base sm:text-sm text-ink max-w-full"
                    value={JSON.stringify([rule.provider, rule.model])}
                    aria-label={`Starting model ${index + 1}`}
                    onChange={(e) => {
                      const [provider, model] = JSON.parse(e.target.value);
                      setDraft({ ...value, rules: value.rules.map((r, i) => i === index ? { ...r, provider, model } : r) });
                      setSaved(false);
                    }}
                  >
                    <option value={JSON.stringify([rule.provider, rule.model])}>{rule.provider} · {rule.model}</option>
                    {choices.filter((c, i, all) => all.findIndex((x) => x.provider.provider === c.provider.provider && x.model.slug === c.model.slug) === i).map((c) => (
                      <option key={c.value} value={JSON.stringify([c.provider.provider, c.model.slug])}>{c.provider.provider} · {c.model.name}</option>
                    ))}
                  </select>
                  <button
                    type="button"
                    className="text-sm text-error"
                    onClick={() => { setDraft({ ...value, rules: value.rules.filter((_, i) => i !== index) }); setSaved(false); }}
                  >
                    Remove rule
                  </button>
                </div>
                <SequenceEditor
                  providers={providers}
                  value={rule.sequence}
                  onChange={(sequence) => {
                    setDraft({ ...value, rules: value.rules.map((r, i) => i === index ? { ...r, sequence } : r) });
                    setSaved(false);
                  }}
                />
              </div>
            ))}
            <div className="flex flex-wrap gap-3 items-center">
              <button
                type="button"
                className="text-primary text-sm disabled:opacity-40"
                disabled={!choices.length}
                onClick={() => {
                  const c = choices.find((c) => !value.rules.some((r) => r.provider === c.provider.provider && r.model === c.model.slug));
                  if (c) setDraft({ ...value, rules: [...value.rules, { provider: c.provider.provider, model: c.model.slug, sequence: [] }] });
                  setSaved(false);
                }}
              >
                + Add starting-model rule
              </button>
              <button
                id="settings-model-fallback-save-btn"
                type="button"
                disabled={fallback.busy || !dirty || value.rules.some((r) => !r.sequence.length)}
                className="rounded-lg bg-primary text-on-primary px-4 py-2.5 sm:py-2 text-sm font-semibold disabled:opacity-50"
                onClick={async () => {
                  const result = await fallback.savePolicy(value);
                  if (result) { setDraft(null); setSaved(true); }
                }}
              >
                Save fallback settings
              </button>
              {dirty && !fallback.busy && <span className="text-xs text-muted">Unsaved changes</span>}
              {saved && !dirty && <span role="status" className="text-sm text-muted">Saved. Existing enrollments keep their saved sequence.</span>}
            </div>
            {!sandbox && <p className="text-xs text-muted">Select a running sandbox to add model and sign-in choices. Rules can be saved for use by future sandboxes.</p>}
          </>
        )}
      </div>
    </SettingsSection>
  );
}
