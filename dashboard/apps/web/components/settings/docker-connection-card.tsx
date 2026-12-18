"use client";

import { useEffect, useRef, useState } from "react";
import { useHostConfig } from "@/hooks/use-dashboard";
import { formatDate } from "@/lib/format";
import {
  createDockerConnection,
  type DockerBusy,
  type DockerConnectionView,
} from "@/lib/docker-connection";
import {
  createDockerPublish,
  dockerHubUrl,
  type DockerPublishView,
} from "@/lib/docker-publish";
import { ConnectionCard, primaryButton, quietButton } from "./connection-fields";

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

export interface DockerImagePanelProps {
  connected: boolean;
  view: DockerPublishView | null;
  busy: boolean;
  error: string;
  onPublish: () => void;
}

/**
 * The sandbox image. Publish copies this revision's environment image from GHCR to the signed-in account's public Docker
 * Hub repository and saves the link that launches use, so no image address is pasted. A newer revision reads as
 * Publish updated image while launches keep the saved image.
 */
export function DockerImagePanel({ connected, view, busy, error, onPublish }: DockerImagePanelProps) {
  if (!connected) {
    return (
      <p className="text-xs text-muted">
        Sign in with Docker above, then publish the sandbox image for Docker Cloud launches.
      </p>
    );
  }
  if (view === null) {
    return error ? (
      <p id="settings-docker-publish-error" role="alert" className="text-xs text-error break-words">
        {error}
      </p>
    ) : (
      <p className="text-sm text-muted">Loading the sandbox image…</p>
    );
  }

  const { job, repository, suggested, current } = view;
  const running = job.state === "running";
  const failed = job.state === "failed";
  const link = repository ? dockerHubUrl(repository) : null;
  const label = failed
    ? "Retry publish"
    : repository && current === false
      ? "Publish updated image"
      : "Publish sandbox image";

  return (
    <div className="space-y-2 border-t border-hairline pt-3 text-sm">
      <p className="font-medium text-ink">Sandbox image</p>

      {repository ? (
        <>
          <p>
            <span className="text-muted">Repository: </span>
            {link ? (
              <a
                id="settings-docker-image-repository"
                className="font-mono text-primary hover:underline"
                href={link}
                target="_blank"
                rel="noreferrer"
              >
                {repository}
              </a>
            ) : (
              <span id="settings-docker-image-repository" className="font-mono">
                {repository}
              </span>
            )}
          </p>
          <p className="text-xs text-muted">
            {current === true
              ? "Ready. Docker launches pull this image by digest."
              : current === false
                ? "A newer Factory revision needs its image here. Launches keep using the saved image until you publish the update."
                : "Launches use this repository. Its current state could not be checked."}
          </p>
        </>
      ) : (
        <p className="text-xs text-muted">
          Publishes a public repository{suggested ? ` named ${suggested}` : ""}, copied from GHCR without a rebuild.
        </p>
      )}

      {running ? (
        <div className="space-y-1">
          <p role="status" className="text-xs text-muted">
            {job.phase}
          </p>
          <ol className="space-y-0.5 text-xs text-muted">
            {job.lines.map((line, index) => (
              <li key={`${index}-${line}`}>{line}</li>
            ))}
          </ol>
        </div>
      ) : (
        <button
          type="button"
          id="settings-docker-publish"
          className={primaryButton}
          disabled={busy}
          onClick={onPublish}
        >
          {busy ? "Publishing…" : label}
        </button>
      )}

      {failed && job.error && (
        <p id="settings-docker-publish-error" role="alert" className="text-xs text-error break-words">
          {job.error}
        </p>
      )}
      {!failed && error && (
        <p id="settings-docker-publish-error" role="alert" className="text-xs text-error break-words">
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

  const [publish] = useState(createDockerPublish);
  const [publishSnapshot, setPublishSnapshot] = useState(() => publish.snapshot());

  useEffect(() => {
    const unsubscribe = publish.subscribe(() => setPublishSnapshot(publish.snapshot()));
    const controller = new AbortController();
    void publish.load(controller.signal);
    return () => {
      controller.abort();
      unsubscribe();
    };
  }, [publish]);

  const publishState = publishSnapshot.view?.job.state;
  const publishRunning = publishState === "running";
  const connectedAccount = snapshot.view?.connection.connected ? snapshot.view.connection.account ?? "" : "";

  useEffect(() => {
    if (!publishRunning) return;
    const timer = window.setInterval(() => void publish.poll(), 2000);
    return () => window.clearInterval(timer);
  }, [publish, publishRunning]);

  // The suggested repository follows the signed-in account, so reload it when sign-in completes or changes.
  useEffect(() => {
    if (connectedAccount) void publish.load();
  }, [publish, connectedAccount]);

  // The launch notice reads the saved Host Configuration, so a finished publication reloads it.
  const hostConfig = useHostConfig();
  const wasRunning = useRef(false);
  useEffect(() => {
    if (publishRunning) wasRunning.current = true;
    else if (wasRunning.current) {
      wasRunning.current = false;
      void hostConfig.load();
    }
  }, [hostConfig, publishRunning]);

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
      <DockerImagePanel
        connected={snapshot.view?.connection.connected === true}
        view={publishSnapshot.view}
        busy={publishSnapshot.busy}
        error={publishSnapshot.error}
        onPublish={() => void publish.start()}
      />
    </ConnectionCard>
  );
}
