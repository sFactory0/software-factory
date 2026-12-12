"use client";

import { useState } from "react";
import type { T3PairingLinkEntry, TrustedDevice } from "@dashboard/types";
import { Link2, Loader2, Plus, X } from "lucide-react";
import { trustedDevicesApi } from "@/lib/trusted-devices-api";
import { appendGeneratedT3Link } from "@/lib/t3-links";
import { T3PairingLinksList } from "@/components/t3-pairing-links-list";

export interface TrustedDeviceT3LinksModalProps {
  device: TrustedDevice | null;
  onClose: () => void;
  onToast: (message: string, type?: "info" | "error" | "success") => void;
}

/** Mints single-use Pairing URLs for the operator's own T3 client from a Trusted Device's saved session. */
export function TrustedDeviceT3LinksModal({ device, onClose, onToast }: TrustedDeviceT3LinksModalProps) {
  const [links, setLinks] = useState<T3PairingLinkEntry[]>([]);
  const [generating, setGenerating] = useState(false);
  const [error, setError] = useState<string | null>(null);

  if (!device) return null;

  async function handleGenerate() {
    if (generating || !device) return;
    setGenerating(true);
    setError(null);
    try {
      const created = await trustedDevicesApi.t3Link(device.id);
      setLinks((prev) => appendGeneratedT3Link(prev, created));
      onToast("New Trusted Device pairing link generated", "success");
    } catch (err) {
      setError(
        `Could not generate a Trusted Device pairing link: ${err instanceof Error ? err.message : String(err)}`,
      );
    } finally {
      setGenerating(false);
    }
  }

  return (
    <div
      role="dialog"
      aria-modal="true"
      aria-label={`${device.name} T3Code Pairing Links`}
      className="fixed inset-0 z-50 overflow-y-auto bg-ink/50 backdrop-blur-xs flex items-end sm:items-center justify-center p-2 sm:p-4"
      onClick={() => {
        if (!generating) onClose();
      }}
    >
      <div
        className="bg-canvas border border-hairline rounded-2xl max-w-lg w-full p-4 sm:p-6 shadow-2xl flex flex-col max-h-[90dvh] overflow-hidden"
        onClick={(event) => event.stopPropagation()}
      >
        <div className="flex items-start justify-between gap-3 border-b border-hairline pb-3 sm:pb-4 flex-shrink-0">
          <div className="min-w-0">
            <h3 className="text-base font-semibold text-ink flex items-center gap-2">
              <Link2 className="w-4 h-4 text-primary flex-shrink-0" />
              <span className="break-words">{device.name} T3Code Links</span>
            </h3>
            <p className="mt-1 text-xs text-muted">
              Use a link in T3 Code on another device to connect to this Trusted Device. Each link works once and
              expires after 24 hours.
            </p>
          </div>
          <button
            type="button"
            disabled={generating}
            onClick={onClose}
            aria-label="Close modal"
            className="p-1.5 -mr-1 text-muted hover:text-ink disabled:opacity-40"
          >
            <X className="w-4 h-4" />
          </button>
        </div>

        <div className="flex-1 min-h-0 overflow-y-auto py-4 space-y-2.5">
          <T3PairingLinksList
            links={links}
            loading={false}
            available={true}
            unavailableReason={null}
            loadError={error}
            onToast={onToast}
            emptyMessage="Generate a single-use Pairing URL for this Trusted Device."
          />
        </div>

        <div className="flex flex-col-reverse sm:flex-row sm:items-center justify-end gap-2 sm:gap-3 pt-3 sm:pt-4 border-t border-hairline flex-shrink-0">
          <button
            type="button"
            disabled={generating}
            onClick={onClose}
            className="w-full sm:w-auto px-4 py-2.5 sm:py-2 rounded-lg bg-surface-soft hover:bg-surface-card border border-hairline text-sm text-ink disabled:opacity-50"
          >
            Close
          </button>
          <button
            type="button"
            disabled={generating}
            onClick={() => void handleGenerate()}
            className="w-full sm:w-auto inline-flex items-center justify-center gap-1.5 px-4 py-2.5 sm:py-2 rounded-lg bg-primary hover:bg-primary-active text-sm font-medium text-on-primary shadow-sm disabled:opacity-50"
          >
            {generating ? <Loader2 className="w-4 h-4 animate-spin" /> : <Plus className="w-4 h-4" />}
            <span>{generating ? "Generating..." : "Generate"}</span>
          </button>
        </div>
      </div>
    </div>
  );
}
