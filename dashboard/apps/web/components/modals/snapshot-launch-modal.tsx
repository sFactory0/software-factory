"use client";

import { useEffect, useState } from "react";
import {
  isSnapshotRestorable,
  type LaunchResponse,
  type ProfileInfo,
  type SandboxLaunchConfig,
} from "@dashboard/types";
import { AlertTriangle, Loader2, Play, X } from "lucide-react";
import { createSignInEligibilityObserver, emptySignInEligibility, signInEligibilityReady } from "@/lib/launch-sign-in-preview";
import { PROVIDER_UI_LIST } from "@/lib/provider-ui";
import {
  buildLaunchSignIns,
  effectiveLaunchChoices,
  initialLaunchChoices,
  launchRefusal,
  type LaunchSignInChoice,
} from "@/lib/sign-ins/launch-accounts";
import { BlockedNotice } from "@/components/blocked-notice";
import { useBlockedReason } from "@/hooks/use-setup-checklist";
import { LaunchSignInPreview } from "./launch-sign-in-preview";
import { ProfileOptionSelect, SnapshotRetainedConfig } from "./launch-option-controls";

export interface SnapshotLaunchTarget {
  image_id: string;
  name?: string | null;
  source_sandbox_name?: string | null;
  profile?: string | null;
  is_vm?: boolean;
  launch_config?: SandboxLaunchConfig | null;
  restorable?: boolean;
}

export interface SnapshotLaunchModalProps {
  target: SnapshotLaunchTarget | null;
  profiles: ProfileInfo[];
  selectedProfile: string;
  onClose: () => void;
  onToast: (message: string, type?: "info" | "error" | "success") => void;
  onLaunched: (result: LaunchResponse) => void;
}

function deriveLaunchName(target: SnapshotLaunchTarget): string {
  if (target.source_sandbox_name?.trim()) return target.source_sandbox_name.trim();

  let baseName = "";
  if (target.name && target.name.trim() && target.name.trim() !== "Unnamed Snapshot") {
    baseName = target.name
      .trim()
      .replace(/[-_ ]*snapshot$/i, "")
      .replace(/[-_ ]+$/, "")
      .trim();
  }
  if (!baseName) {
    baseName = target.image_id.replace(/^im-/, "").slice(0, 8);
  }
  return baseName;
}

export function SnapshotLaunchModal({
  target,
  profiles,
  selectedProfile,
  onClose,
  onToast,
  onLaunched,
}: SnapshotLaunchModalProps) {
  if (!target) return null;
  return (
    <SnapshotLaunchModalContent
      key={target.image_id}
      target={target}
      profiles={profiles}
      selectedProfile={selectedProfile}
      onClose={onClose}
      onToast={onToast}
      onLaunched={onLaunched}
    />
  );
}

function SnapshotLaunchModalContent({
  target,
  profiles,
  selectedProfile,
  onClose,
  onToast,
  onLaunched,
}: SnapshotLaunchModalProps & { target: SnapshotLaunchTarget }) {
  const launchBlocked = useBlockedReason("launch-sandbox") !== null;
  const activeProf = profiles.find((p) => p.active)?.name || profiles[0]?.name || "";
  const restorable = isSnapshotRestorable(target);

  const [profile, setProfile] = useState(
    target.profile || (selectedProfile !== "all" ? selectedProfile : activeProf),
  );
  const [name, setName] = useState(deriveLaunchName(target));
  const [submitting, setSubmitting] = useState(false);
  const [signInView, setSignInView] = useState(emptySignInEligibility);
  const [signInObserver] = useState(() => createSignInEligibilityObserver((...args) => fetch(...args), setSignInView));
  const [signInChoices, setSignInChoices] = useState<Record<string, LaunchSignInChoice>>(() =>
    initialLaunchChoices(PROVIDER_UI_LIST.map((entry) => entry.id)),
  );
  const [signInIssues, setSignInIssues] = useState<Partial<Record<string, string>>>({});
  const signInReady = signInEligibilityReady(signInView);
  const activeSignInChoices = effectiveLaunchChoices(signInChoices, signInView.byProvider);

  useEffect(() => {
    void signInObserver.load();
    return () => signInObserver.cancel();
  }, [signInObserver]);

  async function handleLaunch() {
    if (!restorable || submitting || launchBlocked || !signInReady) return;
    const signIns = buildLaunchSignIns(activeSignInChoices, signInView.byProvider);
    if (!signIns.ok) {
      setSignInIssues(signIns.issues);
      return;
    }
    setSignInIssues({});
    setSubmitting(true);
    try {
      const res = await fetch(`/api/snapshots/${encodeURIComponent(target.image_id)}/launch`, {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({
          profile: profile || null,
          name: name.trim() || deriveLaunchName(target),
          sign_ins: signIns.sign_ins,
        }),
      });
      if (!res.ok) {
        const refusal = launchRefusal(res.status, await res.json().catch(() => null), "Launch failed");
        if (refusal.kind === "account") {
          // Nothing launched: keep every selection, and say why beside that Provider.
          setSignInIssues({ [refusal.provider]: refusal.message });
          void signInObserver.load();
          return;
        }
        throw new Error(refusal.message);
      }
      const data = (await res.json()) as LaunchResponse;
      onLaunched(data);
    } catch (err) {
      onToast(
        `Error launching sandbox: ${err instanceof Error ? err.message : String(err)}`,
        "error",
      );
    } finally {
      setSubmitting(false);
    }
  }

  return (
    <div
      role="dialog"
      aria-modal="true"
      aria-label="Launch Sandbox from Snapshot"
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
            <Play className="w-5 h-5 text-primary" />
            Launch Sandbox from Snapshot
          </h3>
          <button
            type="button"
            disabled={submitting}
            onClick={onClose}
            aria-label="Close modal"
            className="p-1.5 -mr-1 text-muted hover:text-ink"
          >
            <X className="w-4 h-4" />
          </button>
        </div>

        <div className="space-y-4 flex-1 min-h-0 overflow-y-auto py-4">
          <ProfileOptionSelect profiles={profiles} value={profile} onChange={setProfile} />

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

          <div>
            <label className="block text-xs font-medium text-muted mb-1">
              Snapshot Image ID
            </label>
            <input
              type="text"
              value={target.image_id}
              disabled
              className="w-full bg-surface-card border border-hairline rounded-lg px-3 py-2 text-base sm:text-sm text-body font-mono cursor-not-allowed"
            />
          </div>

          <div>
            <label className="block text-xs font-medium text-muted mb-1">
              Sandbox App Name (--name)
            </label>
            <input
              type="text"
              value={name}
              onChange={(e) => setName(e.target.value)}
              disabled={!restorable}
              placeholder="sandbox-name"
              className={`w-full bg-surface-soft border border-hairline rounded-lg px-3 py-2 text-base sm:text-sm text-ink focus:outline-none focus:border-primary ${
                restorable ? "" : "opacity-50 cursor-not-allowed"
              }`}
            />
          </div>

          {restorable && target.launch_config ? (
            <SnapshotRetainedConfig launchConfig={target.launch_config} />
          ) : (
            <div
              role="alert"
              className="p-3 bg-accent-amber/15 border border-accent-amber/40 rounded-xl text-xs text-ink flex items-start gap-2.5"
            >
              <AlertTriangle className="w-4 h-4 text-warning flex-shrink-0 mt-0.5" />
              <div className="space-y-0.5">
                <div className="font-semibold">Frozen Legacy Snapshot</div>
                <p className="text-body">
                  This snapshot has no complete launch configuration and can no longer be launched.
                  Delete it from the Snapshots view when ready.
                </p>
              </div>
            </div>
          )}
        </div>

        <BlockedNotice featureId="launch-sandbox" className="pt-2" />

        <div className="flex flex-col-reverse sm:flex-row sm:items-center justify-end gap-2 sm:gap-3 pt-3 sm:pt-4 border-t border-hairline flex-shrink-0">
          <button
            type="button"
            disabled={submitting}
            onClick={onClose}
            className="w-full sm:w-auto px-4 py-2.5 sm:py-2 rounded-lg bg-surface-soft hover:bg-surface-card border border-hairline text-sm text-ink"
          >
            Cancel
          </button>
          <button
            type="button"
            disabled={submitting || launchBlocked || !restorable || !signInReady}
            onClick={() => void handleLaunch()}
            className="w-full sm:w-auto inline-flex items-center justify-center px-4 py-2.5 sm:py-2 rounded-lg bg-primary hover:bg-primary-active text-sm font-medium text-on-primary shadow-sm disabled:opacity-50"
          >
            {submitting && <Loader2 className="w-4 h-4 mr-2 animate-spin" />}
            Launch Sandbox
          </button>
        </div>
      </div>
    </div>
  );
}
