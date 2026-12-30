"use client";

import { useCallback, useEffect, useRef, useState } from "react";
import type { SandboxSummary, SandboxT3FavoritesResponse } from "@dashboard/types";
import { AlertCircle, Loader2, Star, X } from "lucide-react";
import {
  canConfirmT3Favorites,
  favoriteDiffLines,
  readSandboxT3Favorites,
  syncSandboxT3Favorites,
} from "@/lib/t3-favorites";

export interface T3FavoritesModalProps {
  target: SandboxSummary | null;
  onClose: () => void;
  onToast: (message: string, type?: "info" | "error" | "success") => void;
}

export interface T3FavoritesViewState {
  response: SandboxT3FavoritesResponse | null;
  loading: boolean;
  error: string | null;
  saving: boolean;
  saveError: string | null;
}

export const INITIAL_T3_FAVORITES_STATE: T3FavoritesViewState = {
  response: null,
  loading: true,
  error: null,
  saving: false,
  saveError: null,
};

/** Shows a running sandbox's T3Code favorites against the saved Orchestration Spec and confirms replacement. */
export function T3FavoritesModal({ target, onClose, onToast }: T3FavoritesModalProps) {
  if (!target) return null;
  return (
    <T3FavoritesModalContent
      key={`${target.id}:${target.profile ?? ""}`}
      target={target}
      onClose={onClose}
      onToast={onToast}
    />
  );
}

function T3FavoritesModalContent({
  target,
  onClose,
  onToast,
}: T3FavoritesModalProps & { target: SandboxSummary }) {
  const { id, profile } = target;
  const [state, setState] = useState<T3FavoritesViewState>(INITIAL_T3_FAVORITES_STATE);
  const requestRef = useRef<AbortController | null>(null);

  const load = useCallback(() => {
    requestRef.current?.abort();
    const controller = new AbortController();
    requestRef.current = controller;
    setState((current) => ({ ...current, loading: true, error: null }));
    readSandboxT3Favorites({ id, profile }, controller.signal)
      .then((response) => {
        if (!controller.signal.aborted) {
          setState((current) => ({ ...current, response, loading: false, error: null }));
        }
      })
      .catch((err: unknown) => {
        if (controller.signal.aborted) return;
        setState((current) => ({
          ...current,
          response: null,
          loading: false,
          error: err instanceof Error ? err.message : String(err),
        }));
      });
  }, [id, profile]);

  useEffect(() => {
    load();
    return () => requestRef.current?.abort();
  }, [load]);

  async function confirm() {
    if (state.saving || !canConfirmT3Favorites(state.response)) return;
    setState((current) => ({ ...current, saving: true, saveError: null }));
    try {
      const response = await syncSandboxT3Favorites({ id, profile });
      if (!response.available) {
        setState((current) => ({
          ...current,
          saving: false,
          saveError: response.reason ?? "The sandbox's T3Code favorites could not be read.",
        }));
        return;
      }
      onToast("T3Code favorites saved to the Orchestration Spec.", "success");
      onClose();
    } catch (err: unknown) {
      setState((current) => ({
        ...current,
        saving: false,
        saveError: err instanceof Error ? err.message : String(err),
      }));
    }
  }

  return (
    <T3FavoritesModalView
      target={target}
      state={state}
      onClose={onClose}
      onConfirm={() => void confirm()}
    />
  );
}

export interface T3FavoritesModalViewProps {
  target: SandboxSummary;
  state: T3FavoritesViewState;
  onClose: () => void;
  onConfirm: () => void;
}

/** The confirmation dialog for one state: loading, unavailable, identical, reordered, or a removed/added diff. */
export function T3FavoritesModalView({ target, state, onClose, onConfirm }: T3FavoritesModalViewProps) {
  const { response, loading, error, saving, saveError } = state;
  const confirmable = canConfirmT3Favorites(response);
  const unavailable = response && !response.available
    ? response.reason ?? "The sandbox did not return its T3Code favorites."
    : null;
  const diffLines = response?.available ? favoriteDiffLines(response.diff) : [];

  return (
    <div
      role="dialog"
      aria-modal="true"
      aria-label="Sync T3Code favorites"
      className="fixed inset-0 z-50 overflow-y-auto bg-ink/50 backdrop-blur-xs flex items-end sm:items-center justify-center p-2 sm:p-4"
      onClick={() => {
        if (!saving) onClose();
      }}
    >
      <div
        className="bg-canvas border border-hairline rounded-2xl max-w-2xl w-full p-4 sm:p-6 shadow-2xl flex flex-col max-h-[90dvh] overflow-hidden"
        onClick={(e) => e.stopPropagation()}
      >
        <div className="flex items-start justify-between gap-3 border-b border-hairline pb-3 sm:pb-4 flex-shrink-0">
          <div className="min-w-0">
            <h3 className="text-base font-semibold text-ink flex items-center gap-2">
              <Star className="w-4 h-4 text-primary flex-shrink-0" />
              <span>Sync T3Code favorites</span>
            </h3>
            <div className="mt-1 flex flex-wrap items-center gap-2 text-xs text-muted font-mono">
              <span className="truncate max-w-xs">{target.name || target.id}</span>
              {target.profile && (
                <span className="px-1.5 py-0.5 rounded bg-primary/10 text-primary-active border border-primary/25 text-[11px]">
                  {target.profile}
                </span>
              )}
            </div>
          </div>
          <button
            type="button"
            onClick={onClose}
            aria-label="Close modal"
            disabled={saving}
            className="p-1.5 -mr-1 text-muted hover:text-ink disabled:opacity-40"
          >
            <X className="w-4 h-4" />
          </button>
        </div>

        <div className="flex-1 min-h-0 overflow-y-auto py-4 space-y-4">
          {error && (
            <div
              role="alert"
              className="flex items-start gap-2 rounded-lg border border-error/30 bg-error/10 px-3 py-2.5 text-xs text-error"
            >
              <AlertCircle className="mt-0.5 h-4 w-4 flex-shrink-0" />
              <span className="min-w-0 break-words">Could not read the T3Code favorites: {error}</span>
            </div>
          )}
          {saveError && (
            <div
              role="alert"
              className="flex items-start gap-2 rounded-lg border border-error/30 bg-error/10 px-3 py-2.5 text-xs text-error"
            >
              <AlertCircle className="mt-0.5 h-4 w-4 flex-shrink-0" />
              <span className="min-w-0 break-words">Could not sync the T3Code favorites: {saveError}</span>
            </div>
          )}
          {loading && !response && !error && (
            <div className="py-10 flex flex-col items-center justify-center gap-2 text-xs text-muted">
              <Loader2 className="w-5 h-5 animate-spin text-primary" />
              <span>Reading the T3Code favorites from the sandbox...</span>
            </div>
          )}
          {unavailable && (
            <div
              role="alert"
              className="flex items-start gap-2 rounded-lg border border-error/30 bg-error/10 px-3 py-2.5 text-xs text-error"
            >
              <AlertCircle className="mt-0.5 h-4 w-4 flex-shrink-0" />
              <span className="min-w-0 break-words">Could not read the T3Code favorites: {unavailable}</span>
            </div>
          )}
          {response?.available && (
            <div className="space-y-3">
              <p className="text-xs text-muted">
                Saved in the Orchestration Spec: {response.saved.length} favorite
                {response.saved.length === 1 ? "" : "s"} · In this sandbox: {(response.favorites ?? []).length}
              </p>
              {response.diff.identical ? (
                <div
                  data-testid="t3-favorites-identical"
                  className="rounded-lg border border-hairline bg-surface-soft px-3 py-2.5 text-xs text-muted"
                >
                  No differences. The saved Orchestration Spec favorites already match this sandbox.
                </div>
              ) : (
                <>
                  {response.diff.reordered && (
                    <div
                      data-testid="t3-favorites-reordered"
                      className="rounded-lg border border-warning/40 bg-warning/10 px-3 py-2.5 text-xs text-ink"
                    >
                      Only the order changed. Confirming saves the sandbox order; no favorites are added or removed.
                    </div>
                  )}
                  {diffLines.length > 0 && (
                    <div
                      data-testid="t3-favorites-diff"
                      aria-label="T3Code favorites differences"
                      className="overflow-hidden rounded-lg border border-hairline font-mono text-xs"
                    >
                      {diffLines.map((line, index) => (
                        <div
                          key={`${line.kind}-${index}`}
                          className={
                            line.kind === "removed"
                              ? "bg-error/10 px-3 py-1 text-error"
                              : "bg-success/10 px-3 py-1 text-ink"
                          }
                        >
                          {line.text}
                        </div>
                      ))}
                    </div>
                  )}
                </>
              )}
              <p className="text-xs text-muted">
                Confirming updates only the saved Orchestration Spec default used by future fresh launches.
                No sandbox&apos;s settings are changed; running sandboxes and snapshot restores keep their saved
                favorites.
              </p>
            </div>
          )}
        </div>

        <div className="flex flex-col-reverse sm:flex-row sm:items-center justify-end gap-2 sm:gap-3 pt-3 sm:pt-4 border-t border-hairline flex-shrink-0">
          <button
            type="button"
            onClick={onClose}
            disabled={saving}
            className="w-full sm:w-auto px-4 py-2.5 sm:py-2 rounded-lg bg-surface-soft hover:bg-surface-card border border-hairline text-sm text-ink disabled:opacity-50"
          >
            Cancel
          </button>
          <button
            type="button"
            disabled={!confirmable || loading || saving}
            onClick={onConfirm}
            className="w-full sm:w-auto inline-flex items-center justify-center gap-1.5 px-4 py-2.5 sm:py-2 rounded-lg bg-primary hover:bg-primary-active text-sm font-medium text-on-primary shadow-sm disabled:opacity-50"
          >
            {saving && <Loader2 className="w-4 h-4 animate-spin" />}
            <span>{saving ? "Saving..." : "Replace saved favorites"}</span>
          </button>
        </div>
      </div>
    </div>
  );
}
