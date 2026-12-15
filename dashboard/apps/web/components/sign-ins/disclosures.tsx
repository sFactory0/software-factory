"use client";

import { useRef, useState, type FormEvent } from "react";
import { REMOVAL_COPY } from "@/lib/sign-ins/labels";

export const secondaryButton =
  "rounded-lg border border-hairline bg-canvas px-3 py-2 text-sm text-ink hover:bg-surface-card disabled:opacity-50";
export const dangerButton =
  "rounded-lg border border-hairline bg-canvas px-3 py-2 text-sm text-error hover:bg-surface-card disabled:opacity-50";
export const primaryButton =
  "rounded-lg bg-primary px-4 py-2 text-sm font-medium text-on-primary hover:bg-primary-active disabled:opacity-50";
export const textField =
  "mt-1 block w-full min-w-0 rounded-lg border border-hairline bg-canvas px-3 py-2 text-base text-ink focus:outline-none focus:ring-2 focus:ring-primary/30 sm:text-sm";
const summary = "inline-flex cursor-pointer list-none items-center";

/** A name change behind a disclosure. The form closes once the backend accepts the name. */
export function RenameDisclosure({
  label,
  currentName,
  disabled,
  onSave,
}: {
  label: string;
  currentName: string;
  disabled: boolean;
  onSave: (name: string) => Promise<boolean>;
}) {
  const [name, setName] = useState(currentName);
  const details = useRef<HTMLDetailsElement>(null);

  async function submit(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    const next = name.trim();
    if (!next) return;
    if (next === currentName || (await onSave(next))) {
      if (details.current) details.current.open = false;
    }
  }

  return (
    <details ref={details} className="min-w-0">
      <summary className={`${secondaryButton} ${summary}`}>{label}</summary>
      <form onSubmit={submit} className="mt-2 flex flex-wrap items-end gap-2">
        <label className="min-w-0 flex-1 text-sm">
          New name
          <input
            className={textField}
            value={name}
            maxLength={80}
            required
            onChange={(event) => setName(event.target.value)}
          />
        </label>
        <button type="submit" disabled={disabled || !name.trim()} className={secondaryButton}>
          Save name
        </button>
      </form>
    </details>
  );
}

/** A removal behind a disclosure. The removal copy of spec section 11 is printed inside it, beside the confirm button. */
export function RemoveDisclosure({
  label,
  confirmLabel,
  note,
  disabled,
  onConfirm,
}: {
  label: string;
  confirmLabel: string;
  /** What this removal also removes, such as the account a last Sign-in belongs to. */
  note?: string;
  disabled: boolean;
  onConfirm: () => Promise<boolean>;
}) {
  const details = useRef<HTMLDetailsElement>(null);

  async function confirm() {
    const removed = await onConfirm();
    if (removed && details.current) details.current.open = false;
  }

  return (
    <details ref={details} className="min-w-0">
      <summary className={`${dangerButton} ${summary}`}>{label}</summary>
      <div className="mt-2 space-y-2 rounded-lg border border-hairline bg-canvas p-3 text-sm">
        <p>{REMOVAL_COPY}</p>
        {note && <p className="text-muted">{note}</p>}
        <button type="button" disabled={disabled} onClick={() => void confirm()} className={dangerButton}>
          {confirmLabel}
        </button>
      </div>
    </details>
  );
}
