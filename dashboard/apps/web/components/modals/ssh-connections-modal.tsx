"use client";

import { useCallback, useEffect, useRef, useState } from "react";
import type { SandboxSummary, SshConnectionEntry } from "@dashboard/types";
import { AlertCircle, Check, Copy, KeyRound, Loader2, Plus, Trash2, X } from "lucide-react";
import { copyToClipboard } from "@/lib/format";
import {
  deleteSshConnection,
  fetchSshConnections,
  generateSshConnection,
} from "@/lib/ssh-connections-api";

type Toast = (message: string, type?: "info" | "error" | "success") => void;

export interface SshConnectionsModalProps {
  target: SandboxSummary | null;
  onClose: () => void;
  onToast: Toast;
}

export function SshConnectionsModal({ target, onClose, onToast }: SshConnectionsModalProps) {
  if (!target) return null;
  return (
    <SshConnectionsModalContent
      key={target.id}
      target={target}
      onClose={onClose}
      onToast={onToast}
    />
  );
}

export interface SshConnectionsListProps {
  connections: SshConnectionEntry[];
  loading: boolean;
  available: boolean;
  unavailableReason: string | null;
  loadError: string | null;
  busyUsernames: string[];
  onDelete: (entry: SshConnectionEntry) => void;
  onToast: Toast;
}

/** Renders active SSH Connections with separate copy-command, copy-password, and delete actions. */
export function SshConnectionsList({
  connections,
  loading,
  available,
  unavailableReason,
  loadError,
  busyUsernames,
  onDelete,
  onToast,
}: SshConnectionsListProps) {
  const [copiedKey, setCopiedKey] = useState<string | null>(null);
  const copyTimerRef = useRef<ReturnType<typeof setTimeout> | null>(null);

  useEffect(() => {
    return () => {
      if (copyTimerRef.current) clearTimeout(copyTimerRef.current);
    };
  }, []);

  async function handleCopy(value: string, key: string, toastMessage: string) {
    if (copyTimerRef.current) clearTimeout(copyTimerRef.current);
    const copied = await copyToClipboard(value);
    if (!copied) {
      onToast("Could not copy to clipboard.", "error");
      return;
    }
    setCopiedKey(key);
    copyTimerRef.current = setTimeout(() => {
      setCopiedKey((cur) => (cur === key ? null : cur));
    }, 1500);
    onToast(toastMessage);
  }

  return (
    <>
      {loadError && (
        <div className="flex items-start gap-2 rounded-lg border border-error/30 bg-error/10 px-3 py-2.5 text-xs text-error" role="alert">
          <AlertCircle className="w-4 h-4 flex-shrink-0 mt-0.5" />
          <span>{loadError}</span>
        </div>
      )}

      {loading && connections.length === 0 ? (
        <div className="py-8 flex flex-col items-center justify-center gap-2 text-xs text-muted">
          <Loader2 className="w-5 h-5 animate-spin text-primary" />
          <span>Loading SSH connections...</span>
        </div>
      ) : !loading && !available ? (
        <div className="flex items-start gap-2 rounded-lg border border-hairline bg-surface-soft px-3 py-3 text-xs text-muted">
          <AlertCircle className="w-4 h-4 text-warning flex-shrink-0 mt-0.5" />
          <span>{unavailableReason || "SSH connections are unavailable for this sandbox."}</span>
        </div>
      ) : connections.length === 0 ? (
        <div className="rounded-lg border border-dashed border-hairline bg-surface-soft px-4 py-6 text-center text-xs text-muted">
          No SSH connections yet. Click Generate to create one.
        </div>
      ) : (
        <div className="space-y-2.5">
          {connections.map((entry) => {
            const busy = busyUsernames.includes(entry.username);
            const commandCopied = copiedKey === `command:${entry.username}`;
            const passwordCopied = copiedKey === `password:${entry.username}`;
            return (
              <div
                key={entry.username}
                className="rounded-lg border border-hairline bg-surface-soft px-3 py-3 text-xs space-y-2"
              >
                <div className="flex flex-wrap items-center gap-x-3 gap-y-1 text-[11px] text-muted font-mono">
                  <span className="text-ink font-semibold">{entry.username}</span>
                  <span>{entry.host}:{entry.port}</span>
                  {entry.created_at && <span className="font-sans">{entry.created_at}</span>}
                </div>
                <div className="space-y-1">
                  <div className="text-[11px] text-muted">SSH command</div>
                  <code className="block font-mono break-all text-ink select-all">
                    {entry.command}
                  </code>
                </div>
                <div className="space-y-1">
                  <div className="text-[11px] text-muted">Password</div>
                  <code className="block font-mono break-all text-ink select-all">
                    {entry.password}
                  </code>
                </div>
                <div className="flex flex-wrap items-center gap-2 pt-1">
                  <button
                    type="button"
                    disabled={busy}
                    onClick={() => void handleCopy(entry.command, `command:${entry.username}`, "SSH command copied!")}
                    className="inline-flex items-center gap-1 px-2.5 py-1.5 rounded-md bg-canvas hover:bg-surface-card text-ink border border-hairline font-medium transition-colors disabled:opacity-50"
                    title="Copy SSH command"
                  >
                    {commandCopied ? (
                      <>
                        <Check className="w-3.5 h-3.5 text-success" />
                        <span>Copied</span>
                      </>
                    ) : (
                      <>
                        <Copy className="w-3.5 h-3.5" />
                        <span>Copy command</span>
                      </>
                    )}
                  </button>
                  <button
                    type="button"
                    disabled={busy}
                    onClick={() => void handleCopy(entry.password, `password:${entry.username}`, "SSH password copied!")}
                    className="inline-flex items-center gap-1 px-2.5 py-1.5 rounded-md bg-canvas hover:bg-surface-card text-ink border border-hairline font-medium transition-colors disabled:opacity-50"
                    title="Copy SSH password"
                  >
                    {passwordCopied ? (
                      <>
                        <Check className="w-3.5 h-3.5 text-success" />
                        <span>Copied</span>
                      </>
                    ) : (
                      <>
                        <Copy className="w-3.5 h-3.5" />
                        <span>Copy password</span>
                      </>
                    )}
                  </button>
                  <button
                    type="button"
                    disabled={busy}
                    onClick={() => onDelete(entry)}
                    className="inline-flex items-center gap-1 px-2.5 py-1.5 rounded-md bg-error/10 hover:bg-error/20 text-error border border-error/25 font-medium transition-colors disabled:opacity-50"
                    title={`Delete SSH connection ${entry.username}`}
                  >
                    {busy ? (
                      <Loader2 className="w-3.5 h-3.5 animate-spin" />
                    ) : (
                      <Trash2 className="w-3.5 h-3.5" />
                    )}
                    <span>Delete</span>
                  </button>
                </div>
              </div>
            );
          })}
        </div>
      )}
    </>
  );
}

function SshConnectionsModalContent({
  target,
  onClose,
  onToast,
}: SshConnectionsModalProps & { target: SandboxSummary }) {
  const [connections, setConnections] = useState<SshConnectionEntry[]>([]);
  const [loading, setLoading] = useState(true);
  const [available, setAvailable] = useState(true);
  const [unavailableReason, setUnavailableReason] = useState<string | null>(null);
  const [loadError, setLoadError] = useState<string | null>(null);
  const [generating, setGenerating] = useState(false);
  const [busyUsernames, setBusyUsernames] = useState<string[]>([]);

  const listRef = useRef<HTMLDivElement | null>(null);

  const reload = useCallback(
    async (signal?: AbortSignal, silent = false) => {
      try {
        const parsed = await fetchSshConnections(target.id, signal);
        if (signal?.aborted) return;
        setAvailable(parsed.available);
        setUnavailableReason(parsed.reason ?? null);
        setConnections(parsed.connections);
        setLoadError(null);
      } catch (err) {
        if (signal?.aborted || (err instanceof Error && err.name === "AbortError")) return;
        const msg = err instanceof Error ? err.message : String(err);
        setLoadError(msg);
        if (!silent) onToast(`Could not load SSH connections: ${msg}`, "error");
      } finally {
        if (!signal?.aborted) setLoading(false);
      }
    },
    [target.id, onToast],
  );

  useEffect(() => {
    const controller = new AbortController();
    void reload(controller.signal);
    return () => controller.abort();
  }, [reload]);

  const busy = generating || busyUsernames.length > 0;

  async function handleGenerate() {
    if (busy || loading || !available) return;
    setGenerating(true);
    try {
      await generateSshConnection(target.id);
      await reload(undefined, true);
      onToast("New SSH connection generated", "success");
      requestAnimationFrame(() => {
        if (listRef.current) {
          listRef.current.scrollTop = listRef.current.scrollHeight;
        }
      });
    } catch (err) {
      onToast(
        `Could not generate SSH connection: ${err instanceof Error ? err.message : String(err)}`,
        "error",
      );
    } finally {
      setGenerating(false);
    }
  }

  async function handleDelete(entry: SshConnectionEntry) {
    if (busy) return;
    setBusyUsernames([entry.username]);
    try {
      await deleteSshConnection(target.id, entry.username);
      await reload(undefined, true);
      onToast(`SSH connection ${entry.username} deleted`, "success");
    } catch (err) {
      onToast(
        `Could not delete SSH connection: ${err instanceof Error ? err.message : String(err)}`,
        "error",
      );
    } finally {
      setBusyUsernames([]);
    }
  }

  return (
    <div
      role="dialog"
      aria-modal="true"
      aria-label="SSH Connections"
      className="fixed inset-0 z-50 overflow-y-auto bg-ink/50 backdrop-blur-xs flex items-end sm:items-center justify-center p-2 sm:p-4"
      onClick={() => {
        if (!busy) onClose();
      }}
    >
      <div
        className="bg-canvas border border-hairline rounded-2xl max-w-lg w-full p-4 sm:p-6 shadow-2xl flex flex-col max-h-[90dvh] overflow-hidden"
        onClick={(e) => e.stopPropagation()}
      >
        <div className="flex items-start justify-between gap-3 border-b border-hairline pb-3 sm:pb-4 flex-shrink-0">
          <div className="min-w-0">
            <h3 className="text-base font-semibold text-ink flex items-center gap-2">
              <KeyRound className="w-4 h-4 text-primary flex-shrink-0" />
              <span>SSH Connections</span>
            </h3>
            <div className="mt-1 flex flex-wrap items-center gap-2 text-xs text-muted font-mono">
              <span className="truncate max-w-xs">{target.name || target.id}</span>
              {target.profile && (
                <span className="px-1.5 py-0.5 rounded bg-primary/10 text-primary-active border border-primary/25 text-[11px]">
                  {target.profile}
                </span>
              )}
              {loading && (
                <span className="inline-flex items-center gap-1 font-sans text-[11px] text-muted">
                  <Loader2 className="w-3 h-3 animate-spin" />
                  Syncing
                </span>
              )}
            </div>
          </div>

          <button
            type="button"
            disabled={busy}
            onClick={onClose}
            aria-label="Close modal"
            className="p-1.5 -mr-1 text-muted hover:text-ink disabled:opacity-40"
          >
            <X className="w-4 h-4" />
          </button>
        </div>

        <div ref={listRef} className="flex-1 min-h-0 overflow-y-auto py-4 space-y-2.5">
          <SshConnectionsList
            connections={connections}
            loading={loading}
            available={available}
            unavailableReason={unavailableReason}
            loadError={loadError}
            busyUsernames={busyUsernames}
            onDelete={(entry) => void handleDelete(entry)}
            onToast={onToast}
          />
        </div>

        <div className="flex flex-col-reverse sm:flex-row sm:items-center justify-end gap-2 sm:gap-3 pt-3 sm:pt-4 border-t border-hairline flex-shrink-0">
          <button
            type="button"
            disabled={busy}
            onClick={onClose}
            className="w-full sm:w-auto px-4 py-2.5 sm:py-2 rounded-lg bg-surface-soft hover:bg-surface-card border border-hairline text-sm text-ink disabled:opacity-50"
          >
            Close
          </button>
          <button
            type="button"
            disabled={loading || busy || !available || Boolean(loadError)}
            onClick={() => void handleGenerate()}
            className="w-full sm:w-auto inline-flex items-center justify-center gap-1.5 px-4 py-2.5 sm:py-2 rounded-lg bg-primary hover:bg-primary-active text-sm font-medium text-on-primary shadow-sm disabled:opacity-50"
          >
            {generating ? (
              <Loader2 className="w-4 h-4 animate-spin" />
            ) : (
              <Plus className="w-4 h-4" />
            )}
            <span>{generating ? "Generating..." : "Generate"}</span>
          </button>
        </div>
      </div>
    </div>
  );
}
