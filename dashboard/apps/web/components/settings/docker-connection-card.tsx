"use client";

import { useEffect, useState } from "react";
import { formatDate } from "@/lib/format";
import {
  createDockerConnection,
  type DockerBusy,
  type DockerConnectionView,
} from "@/lib/docker-connection";
import { ConnectionCard, SettingField, primaryButton, quietButton } from "./connection-fields";

export interface DockerConnectionPanelProps {
  view: DockerConnectionView | null;
  busy: DockerBusy;
  error: string;
  onSignIn: () => void;
  onPoll: () => void;
  onCancel: () => void;
  onDisconnect: () => void;
}

/**
 * The Docker sign-in states: a device-flow code awaiting approval, the connected account and its expiry, or the
 * sign-in button. It is presentational so the states can be rendered without a backend.
 */
export function DockerConnectionPanel({ view, busy, error, onSignIn, onPoll, onCancel, onDisconnect }: DockerConnectionPanelProps) {
  const connection = view?.connection ?? null;
  const pending = view?.pending ?? null;
  const connected = connection?.connected === true;

  return (
    <div className="space-y-3">
      {view === null && !error && <p className="text-sm text-muted">Loading Docker connection…</p>}

      {(view !== null || error !== "") && !connected && !pending && (
        <button type="button" id="settings-docker-sign-in" className={primaryButton} disabled={busy !== null} onClick={onSignIn}>
          {busy === "start" ? "Starting…" : "Sign in with Docker"}
        </button>
      )}

      {pending && (
        <div className="space-y-2 rounded-lg border border-hairline bg-surface-card p-3 text-sm">
          <p>
            Enter the code <code id="settings-docker-user-code" className="font-mono text-base tracking-wider text-ink">{pending.user_code}</code>{" "}
            at{" "}
            <a
              id="settings-docker-open"
              className="text-primary hover:underline"
              href={pending.verification_uri_complete ?? pending.verification_uri}
              target="_blank"
              rel="noreferrer"
            >
              Open Docker
            </a>
            .
          </p>
          <p role="status" className="text-xs text-muted">
            Waiting for approval…
          </p>
          <div className="flex flex-wrap gap-2">
            <button type="button" id="settings-docker-check" className={quietButton} disabled={busy !== null} onClick={onPoll}>
              Check now
            </button>
            <button type="button" id="settings-docker-cancel" className={quietButton} disabled={busy !== null} onClick={onCancel}>
              {busy === "cancel" ? "Cancelling…" : "Cancel"}
            </button>
          </div>
        </div>
      )}

      {connected && connection && (
        <div className="space-y-2 text-sm">
          <p>
            <span className="text-muted">Account: </span>
            <span id="settings-docker-account">{connection.account || "Docker account"}</span>
          </p>
          <p className="text-xs text-muted">
            Session expires{" "}
            <time dateTime={connection.expires_at ?? undefined}>{formatDate(connection.expires_at)}</time>.
          </p>
          {connection.scope && (
            <p className="text-xs text-muted">
              Scope: <span className="font-mono text-ink">{connection.scope}</span>
            </p>
          )}
          <div className="flex flex-wrap gap-2">
            <button type="button" id="settings-docker-reconnect" className={quietButton} disabled={busy !== null} onClick={onSignIn}>
              {busy === "start" ? "Starting…" : "Reconnect"}
            </button>
            <button
              type="button"
              id="settings-docker-disconnect"
              className={`${quietButton} text-error`}
              disabled={busy !== null}
              onClick={onDisconnect}
            >
              {busy === "disconnect" ? "Disconnecting…" : "Disconnect"}
            </button>
          </div>
        </div>
      )}

      {error && (
        <p id="settings-docker-error" role="alert" className="text-xs text-error break-words">
          {error}
        </p>
      )}
    </div>
  );
}

/**
 * Docker (Docker Cloud Sandboxes): one host-wide Docker account approved in the browser. The card polls the device
 * flow on the interval Docker returns, and every failure reads as fixed text so no part of a token can appear here.
 */
export function DockerConnectionCard() {
  const [client] = useState(createDockerConnection);
  const [snapshot, setSnapshot] = useState(() => client.snapshot());

  useEffect(() => {
    const unsubscribe = client.subscribe(() => setSnapshot(client.snapshot()));
    const controller = new AbortController();
    void client.load(controller.signal);
    return () => {
      controller.abort();
      unsubscribe();
    };
  }, [client]);

  const userCode = snapshot.view?.pending?.user_code ?? null;
  const interval = snapshot.view?.pending?.interval;

  useEffect(() => {
    if (!userCode) return;
    const timer = window.setInterval(() => void client.poll(), Math.max(interval ?? 5, 2) * 1000);
    return () => window.clearInterval(timer);
  }, [client, userCode, interval]);

  return (
    <ConnectionCard
      id="settings-docker"
      title="Docker"
      description="Docker Cloud Sandboxes use a browser-approved Docker account. The session stays on the Factory Host."
    >
      <DockerConnectionPanel
        view={snapshot.view}
        busy={snapshot.busy}
        error={snapshot.error}
        onSignIn={() => void client.start()}
        onPoll={() => void client.poll()}
        onCancel={() => void client.cancel()}
        onDisconnect={() => void client.disconnect()}
      />
      <SettingField
        itemKey="docker_image_repository"
        label="Docker image repository"
        help="The public Docker Hub mirror of the Development Sandbox Environment Image, copied there by the Environment Image workflow using the DOCKERHUB_USERNAME and DOCKERHUB_TOKEN repository secrets. Docker Cloud launches fail before starting until this names the mirror, for example docker.io/<account>/software-factory-environment."
        placeholder="docker.io/<account>/software-factory-environment"
      />
    </ConnectionCard>
  );
}
