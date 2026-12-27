"use client";

import { useEffect, useState } from "react";
import { Loader2 } from "lucide-react";
import {
  FactoryHostActivateSchema,
  FactoryHostCandidateSchema,
  FactoryHostProbeSchema,
  FactoryHostTestSchema,
  FactoryHostViewSchema,
  type FactoryHostCandidate,
  type FactoryHostDeployment,
  type FactoryHostProbe,
  type FactoryHostView,
} from "@dashboard/types";
import { extractApiError, formatDate } from "@/lib/format";
import { primaryButton, quietButton } from "./connection-fields";

const field =
  "w-full bg-canvas border border-hairline focus:border-primary rounded-lg px-3 py-2.5 sm:py-2 text-base sm:text-sm text-ink focus:outline-none";

async function request<T>(path: string, init: RequestInit, parse: (body: unknown) => T): Promise<T> {
  const response = await fetch(path, { cache: "no-store", ...init });
  if (!response.ok) throw new Error((await extractApiError(response)).message);
  return parse(await response.json());
}

/**
 * Factory Settings → Connections → Factory Host (ADR 0185). The operator fetches the host's public key
 * fingerprints without trusting them, compares one with the host, and only then verifies SSH and saves the
 * connection. A failed verification leaves the working connection untouched.
 */
export function FactoryHostCard() {
  const [view, setView] = useState<FactoryHostView | null>(null);
  const [host, setHost] = useState("");
  const [user, setUser] = useState("root");
  const [port, setPort] = useState("22");
  const [privateKey, setPrivateKey] = useState("");
  const [candidate, setCandidate] = useState<FactoryHostCandidate | null>(null);
  const [probe, setProbe] = useState<FactoryHostProbe | null>(null);
  const [confirmed, setConfirmed] = useState(false);
  const [busy, setBusy] = useState<"load" | "probe" | "activate" | "test" | null>(null);
  const [error, setError] = useState("");
  const [notice, setNotice] = useState("");
  const [deployment, setDeployment] = useState<FactoryHostDeployment | null>(null);

  function adopt(next: FactoryHostView) {
    setView(next);
    setHost(next.host ?? "");
    setUser(next.user ?? "root");
    setPort(next.port ?? "22");
  }

  useEffect(() => {
    let live = true;
    request("/api/factory-host", {}, (body) => FactoryHostViewSchema.parse(body))
      .then((next) => {
        if (live) adopt(next);
      })
      .catch((err) => {
        if (live) setError(err instanceof Error ? err.message : "The Factory Host connection could not be loaded.");
      });
    return () => {
      live = false;
    };
  }, []);

  async function runLoadCandidate() {
    setBusy("load");
    setError("");
    setNotice("");
    setProbe(null);
    setConfirmed(false);
    setDeployment(null);
    try {
      const next = await request(
        "/api/factory-host/candidate",
        {},
        (body) => FactoryHostCandidateSchema.parse(body),
      );
      setCandidate(next);
      setHost(next.host);
      setUser(next.user);
      setPort(next.port);
      setPrivateKey("");
    } catch (err) {
      setCandidate(null);
      setError(err instanceof Error ? err.message : "The saved factory host environment could not be loaded.");
    } finally {
      setBusy(null);
    }
  }

  function clearCandidate() {
    setCandidate(null);
    setProbe(null);
    setConfirmed(false);
    setPrivateKey("");
    setNotice("");
    setError("");
    if (view) {
      adopt(view);
    } else {
      setHost("");
      setUser("root");
      setPort("22");
    }
  }

  async function runProbe() {
    setBusy("probe");
    setError("");
    setNotice("");
    setProbe(null);
    setConfirmed(false);
    try {
      const next = await request(
        "/api/factory-host/probe",
        { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify({ host, port }) },
        (body) => FactoryHostProbeSchema.parse(body),
      );
      setProbe(next);
      setPort(next.port);
      setNotice("Compare one fingerprint below with the host (provider console or host itself) before confirming.");
    } catch (err) {
      setError(err instanceof Error ? err.message : "The host keys could not be fetched.");
    } finally {
      setBusy(null);
    }
  }

  async function runActivate() {
    if (!probe) return;
    const useLoadedKey =
      !!candidate &&
      candidate.key_available &&
      candidate.host === host.trim() &&
      candidate.user === user.trim() &&
      candidate.port === port.trim() &&
      privateKey.trim().length === 0;
    setBusy("activate");
    setError("");
    setNotice("");
    setDeployment(null);
    try {
      const result = await request(
        "/api/factory-host/activate",
        {
          method: "POST",
          headers: { "Content-Type": "application/json" },
          body: JSON.stringify({
            host: probe.host,
            user,
            port: probe.port,
            private_key: useLoadedKey ? undefined : privateKey.trim() || undefined,
            fingerprints: probe.keys.map((key) => key.fingerprint),
            use_project_store_key: useLoadedKey,
          }),
        },
        (body) => FactoryHostActivateSchema.parse(body),
      );
      adopt(result.item);
      setPrivateKey("");
      setCandidate(null);
      setProbe(null);
      setConfirmed(false);
      setDeployment(result.deployment);
      setNotice("The connection answered over SSH and is now the active Factory Host connection.");
    } catch (err) {
      setError(err instanceof Error ? err.message : "The connection could not be verified.");
    } finally {
      setBusy(null);
    }
  }

  async function runTest() {
    setBusy("test");
    setError("");
    setNotice("");
    try {
      const result = await request(
        "/api/factory-host/test",
        { method: "POST", headers: { "Content-Type": "application/json" }, body: "{}" },
        (body) => FactoryHostTestSchema.parse(body),
      );
      setNotice(result.detail);
    } catch (err) {
      setError(err instanceof Error ? err.message : "The saved connection could not be tested.");
    } finally {
      setBusy(null);
    }
  }

  async function loadKeyFile(file: File | undefined) {
    if (!file) return;
    setError("");
    if (file.size > 64 * 1024) {
      setError("The selected key file is larger than 64 KB; paste the private key instead.");
      return;
    }
    try {
      setPrivateKey(await file.text());
    } catch {
      setError("The selected key file could not be read.");
    }
  }

  const candidateMatches =
    !!candidate && candidate.host === host.trim() && candidate.user === user.trim() && candidate.port === port.trim();
  const useCandidateKey = !!candidate && candidate.key_available && candidateMatches && privateKey.trim().length === 0;
  const canProbe = host.trim().length > 0 && port.trim().length > 0 && busy === null;
  const canActivate =
    !!probe &&
    confirmed &&
    busy === null &&
    (privateKey.trim().length > 0 || useCandidateKey || (!!view?.configured && !candidate));

  return (
    <section id="settings-factory-host" className="bg-surface-soft border border-hairline rounded-2xl p-4 sm:p-6 shadow-sm space-y-4 scroll-mt-4">
      <div>
        <h4 className="text-base font-semibold text-ink">Factory Host</h4>
        <p className="text-xs sm:text-sm text-muted">
          The address, SSH user, port, and private key this Factory uses for its host. You can load the values from the
          saved environment; the private key stays on the backend and is write-only. It is delivered only to sandboxes
          launched for the software-factory repository. Deployment workers receive their own protected snapshot, so
          they keep working while the Factory Backend is unavailable.
        </p>
      </div>

      <p className="text-xs sm:text-sm text-muted" data-factory-host-state={view?.source ?? "loading"}>
        {!view && "Loading the Factory Host connection…"}
        {view?.source === "bootstrap" &&
          "Using the bootstrap configuration from .env. Save a verified connection to make it authoritative."}
        {view && view.source === null &&
          "No Factory Host connection is saved and no bootstrap host is set. Enter the host and key below."}
        {view?.source === "saved" && (
          <>
            Saved connection{" "}
            <span className="font-mono text-ink">
              {view.user}@{view.host}:{view.port}
            </span>
            {view.verified_at ? ` · verified ${formatDate(view.verified_at)}` : ""}
          </>
        )}
      </p>

      <div className="rounded-lg border border-hairline bg-surface-card p-3 sm:p-4 space-y-2" data-factory-host-candidate={candidate ? "loaded" : "idle"}>
        <div className="flex flex-col sm:flex-row sm:items-start sm:justify-between gap-2">
          <div className="space-y-1">
            <p className="text-xs sm:text-sm font-semibold text-ink">Load from the saved environment</p>
            <p className="text-xs text-muted">
              Fill the host, SSH user, and port from the software-factory environment. The private key stays on the
              backend; nothing is saved until you confirm a fingerprint and activate.
            </p>
          </div>
          <button
            type="button"
            id="settings-factory-host-load"
            className={quietButton}
            disabled={busy !== null || !view}
            onClick={() => void runLoadCandidate()}
          >
            {busy === "load" && <Loader2 className="w-4 h-4 animate-spin" />}
            {busy === "load" ? "Loading…" : "Load from saved environment"}
          </button>
        </div>
        {candidate && (
          <div className="space-y-1 text-xs text-muted">
            <p>{candidate.detail}</p>
            {candidate.key_available ? (
              <p>
                Private key loaded:{" "}
                <span className="font-mono text-ink">{candidate.private_key_hint || "hidden"}</span>
              </p>
            ) : (
              <p className="text-error">{candidate.warning}</p>
            )}
            {!candidateMatches && (
              <p className="text-error">
                The loaded key is bound to <span className="font-mono">{candidate.host}</span>. Paste a key to use the
                edited values, or clear the loaded values.
              </p>
            )}
            <button
              type="button"
              id="settings-factory-host-clear-candidate"
              className={quietButton}
              onClick={clearCandidate}
            >
              Clear loaded values
            </button>
          </div>
        )}
      </div>

      {view?.configured && (
        <div className="space-y-1 text-xs text-muted">
          <p>
            Saved key: <span className="font-mono text-ink">{view.private_key_hint || "hidden"}</span>
          </p>
          {view.keys.length > 0 && (
            <ul className="space-y-0.5" data-factory-host-fingerprints="saved">
              {view.keys.map((key) => (
                <li key={key.fingerprint} className="font-mono break-all">
                  {key.key_type} {key.fingerprint}
                </li>
              ))}
            </ul>
          )}
          <button type="button" id="settings-factory-host-test" className={quietButton} disabled={busy !== null} onClick={() => void runTest()}>
            {busy === "test" && <Loader2 className="w-4 h-4 animate-spin" />}
            {busy === "test" ? "Testing…" : "Test connection"}
          </button>
          {deployment && (
            <p className={deployment.synced ? "text-muted" : "text-error"} data-deployment-sync={deployment.state}>
              {deployment.detail}
            </p>
          )}
        </div>
      )}

      <div className="grid gap-3 sm:grid-cols-12">
        <div className="sm:col-span-6 space-y-1">
          <label htmlFor="settings-factory-host-host" className="block text-sm font-semibold text-ink">
            Host name or IP address
          </label>
          <input
            id="settings-factory-host-host"
            className={field}
            value={host}
            placeholder="factory.example.com"
            spellCheck={false}
            autoComplete="off"
            onChange={(event) => setHost(event.target.value)}
          />
        </div>
        <div className="sm:col-span-4 space-y-1">
          <label htmlFor="settings-factory-host-user" className="block text-sm font-semibold text-ink">
            SSH user
          </label>
          <input
            id="settings-factory-host-user"
            className={field}
            value={user}
            placeholder="root"
            spellCheck={false}
            autoComplete="off"
            onChange={(event) => setUser(event.target.value)}
          />
        </div>
        <div className="sm:col-span-2 space-y-1">
          <label htmlFor="settings-factory-host-port" className="block text-sm font-semibold text-ink">
            Port
          </label>
          <input
            id="settings-factory-host-port"
            className={field}
            value={port}
            inputMode="numeric"
            autoComplete="off"
            onChange={(event) => setPort(event.target.value)}
          />
        </div>
      </div>

      <div className="space-y-2">
        <label htmlFor="settings-factory-host-key" className="block text-sm font-semibold text-ink">
          SSH private key
        </label>
        <p className="text-xs text-muted">
          {view?.configured
            ? "Leave empty to keep the saved key, or paste a replacement."
            : "Paste one unencrypted private key, from the BEGIN line through the END line."}
        </p>
        <textarea
          id="settings-factory-host-key"
          className={`${field} font-mono min-h-28`}
          value={privateKey}
          placeholder="-----BEGIN OPENSSH PRIVATE KEY-----"
          spellCheck={false}
          autoComplete="new-password"
          onChange={(event) => setPrivateKey(event.target.value)}
        />
        <label className="block text-xs text-muted" htmlFor="settings-factory-host-key-file">
          Or choose the key file to paste its contents here. It is sent only when you activate the connection.
        </label>
        <input
          id="settings-factory-host-key-file"
          type="file"
          className="block w-full text-xs text-muted file:mr-3 file:rounded-lg file:border file:border-hairline file:bg-surface-card file:px-3 file:py-1.5 file:text-xs file:font-semibold file:text-ink"
          onChange={(event) => void loadKeyFile(event.target.files?.[0])}
        />
      </div>

      <div className="flex flex-col sm:flex-row gap-2">
        <button type="button" id="settings-factory-host-probe" className={primaryButton} disabled={!canProbe} onClick={() => void runProbe()}>
          {busy === "probe" && <Loader2 className="w-4 h-4 animate-spin" />}
          {busy === "probe" ? "Fetching…" : "Fetch host fingerprint"}
        </button>
        <button type="button" id="settings-factory-host-activate" className={primaryButton} disabled={!canActivate} onClick={() => void runActivate()}>
          {busy === "activate" && <Loader2 className="w-4 h-4 animate-spin" />}
          {busy === "activate" ? "Verifying…" : "Verify and activate"}
        </button>
      </div>

      {probe && (
        <div className="space-y-2" data-factory-host-probe={probe.host}>
          <p className="text-xs text-muted">{probe.detail}</p>
          <ul className="space-y-1">
            {probe.keys.map((key) => (
              <li key={key.fingerprint} className="font-mono text-xs break-all">
                {key.key_type} {key.fingerprint}
              </li>
            ))}
          </ul>
          <label className="flex items-start gap-2 text-xs text-muted">
            <input
              id="settings-factory-host-confirm"
              type="checkbox"
              checked={confirmed}
              onChange={(event) => setConfirmed(event.target.checked)}
            />
            <span>
              I compared at least one fingerprint above with the host through another channel (the provider console or
              the host itself).
            </span>
          </label>
        </div>
      )}

      {error && (
        <p role="alert" className="text-xs text-error break-words">
          {error}
        </p>
      )}
      {notice && <p className="text-xs text-muted">{notice}</p>}
    </section>
  );
}
