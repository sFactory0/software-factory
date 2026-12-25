"use client";

import { useState } from "react";
import { callApi, describeError } from "@/lib/client-api";

/**
 * Downloads the plain-text backup of every repository. The dashboard mints a grant, then the browser
 * downloads straight from the host, so the archive does not pass through this app (ADR 0199).
 */
export function BackupButton() {
  const [message, setMessage] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);

  async function download() {
    setMessage(null);
    setBusy(true);
    try {
      const grant = await callApi<{ url: string }>("/api/backup/grant", "POST");
      window.location.assign(grant.url);
    } catch (error) {
      setMessage(describeError(error));
    } finally {
      setBusy(false);
    }
  }

  return (
    <div className="backup">
      <button type="button" onClick={download} disabled={busy}>
        Download backup of all repositories
      </button>
      {message ? <p role="alert" className="error">{message}</p> : null}
    </div>
  );
}
