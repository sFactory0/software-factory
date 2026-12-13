"use client";

import Link from "next/link";
import { useCallback, useEffect, useState } from "react";
import type { VercelCommit, VercelConnection, VercelHosting, VercelProject } from "@dashboard/types";
import { vercelApi } from "@/lib/vercel";

const message = (err: unknown, fallback: string) => (err instanceof Error ? err.message : fallback);
const ACTIVE = new Set(["QUEUED", "INITIALIZING", "BUILDING"]);

function stateClass(state: string | null | undefined) {
  if (state === "READY") return "bg-success/10 text-success";
  if (state === "ERROR" || state === "CANCELED") return "bg-error/10 text-error";
  return "bg-surface-card text-muted";
}

/**
 * One Factory Project's Vercel Hosting: link a Vercel project, prepare the repository so pushes do not build,
 * and deploy exactly one selected commit. Nothing here deploys automatically (ADR 0196).
 */
export function ProjectVercelPanel({
  repo,
  initial,
  onReload,
  onNotify,
}: {
  repo: string;
  initial?: VercelHosting | null;
  onReload?: () => Promise<void> | void;
  onNotify?: (text: string, type?: "success" | "error" | "info") => void;
}) {
  const [hosting, setHosting] = useState<VercelHosting | null>(initial ?? null);
  const [connection, setConnection] = useState<VercelConnection | null>(null);
  const [projects, setProjects] = useState<VercelProject[]>([]);
  const [projectId, setProjectId] = useState("");
  const [commits, setCommits] = useState<VercelCommit[]>([]);
  const [commit, setCommit] = useState("");
  const [busy, setBusy] = useState<string | null>(null);
  const [error, setError] = useState<string | null>(null);

  const load = useCallback(async (signal?: AbortSignal) => {
    const [nextHosting, nextConnection] = await Promise.all([
      vercelApi.hosting(repo, signal),
      vercelApi.connection(signal),
    ]);
    setHosting(nextHosting);
    setConnection(nextConnection);
  }, [repo]);

  useEffect(() => {
    const controller = new AbortController();
    void Promise.resolve()
      .then(() => load(controller.signal))
      .catch((err) => {
        if (!controller.signal.aborted) setError(message(err, "Vercel hosting could not be read"));
      });
    return () => controller.abort();
  }, [load]);

  async function loadProjects() {
    setBusy("projects");
    setError(null);
    try {
      const listed = await vercelApi.projects();
      setProjects(listed.projects);
      const match = listed.projects.find((item) => item.repo?.split("/").pop()?.toLowerCase() === repo.toLowerCase());
      setProjectId(match?.id ?? "");
    } catch (err) {
      setError(message(err, "Vercel projects could not be read"));
    } finally {
      setBusy(null);
    }
  }

  async function act(key: string, action: () => Promise<VercelHosting>, success: string) {
    setBusy(key);
    setError(null);
    try {
      const next = await action();
      setHosting(next);
      onNotify?.(success, "success");
      await onReload?.();
    } catch (err) {
      const text = message(err, "Vercel request failed");
      setError(text);
      onNotify?.(text, "error");
    } finally {
      setBusy(null);
    }
  }

  async function loadCommits() {
    setBusy("commits");
    setError(null);
    try {
      const listed = await vercelApi.commits(repo);
      setCommits(listed.commits);
      setCommit(listed.commits[0]?.sha ?? "");
    } catch (err) {
      setError(message(err, "Commits could not be read"));
    } finally {
      setBusy(null);
    }
  }

  const connected = connection?.connected === true;
  const linked = hosting?.linked === true;
  const project = hosting?.project;

  return (
    <section aria-labelledby="project-vercel" className="space-y-3 rounded-2xl border border-hairline bg-surface-soft p-4 sm:p-5">
      <div className="flex flex-wrap items-start justify-between gap-2">
        <div>
          <h3 id="project-vercel" className="text-sm font-semibold text-ink">Vercel hosting · {repo}</h3>
          <p className="mt-1 text-xs text-muted">
            Deploy one selected commit on request. Commits, pull requests, and merges do not trigger a Vercel build.
          </p>
        </div>
        <span className={`rounded-full px-2 py-0.5 text-[10px] font-semibold uppercase tracking-wide ${stateClass(hosting?.latest?.state)}`}>
          {hosting?.latest?.state || (linked ? "Not deployed" : connected ? "Not linked" : "Not connected")}
        </span>
      </div>

      {error && <p role="alert" className="rounded-xl border border-danger/40 bg-danger/10 px-3 py-2 text-xs text-ink">{error}</p>}

      {!connected && (
        <p className="rounded-xl border border-hairline bg-canvas px-3 py-2 text-xs text-muted">
          Connect Vercel in <Link href="/settings?section=connections#settings-vercel" className="text-primary hover:underline">Settings → Connections → Vercel</Link> first.
        </p>
      )}

      {connected && !linked && (
        <div className="space-y-2">
          <p className="text-xs text-muted">
            Select the Vercel project already connected to this repository. If it is missing, import the repository on
            Vercel first.
          </p>
          <div className="flex flex-wrap gap-2">
            <select
              aria-label="Vercel project"
              value={projectId}
              onChange={(event) => setProjectId(event.target.value)}
              className="min-w-56 flex-1 rounded-lg border border-hairline bg-canvas px-3 py-2 text-sm"
            >
              <option value="">{projects.length ? "Choose a Vercel project…" : "Load Vercel projects…"}</option>
              {projects.map((item) => (
                <option key={item.id} value={item.id}>
                  {item.name}{item.repo ? ` · ${item.repo}` : ""}
                </option>
              ))}
            </select>
            <button
              type="button"
              disabled={busy !== null}
              onClick={() => void loadProjects()}
              className="rounded-lg border border-hairline px-3 py-2 text-sm disabled:opacity-50"
            >
              {busy === "projects" ? "Loading…" : "Load projects"}
            </button>
            <button
              type="button"
              disabled={!projectId || busy !== null}
              onClick={() => void act("link", () => vercelApi.link(repo, projectId), `Linked ${repo} to Vercel hosting.`)}
              className="rounded-lg bg-primary px-4 py-2 text-sm font-medium text-on-primary disabled:opacity-50"
            >
              {busy === "link" ? "Linking…" : "Link project"}
            </button>
          </div>
        </div>
      )}

      {linked && project && (
        <div className="space-y-3">
          <div className="grid gap-2 text-xs sm:grid-cols-2">
            <p><span className="text-muted">Vercel project: </span>{project.project_name}</p>
            <p><span className="text-muted">Production branch: </span><span className="font-mono">{project.branch}</span></p>
          </div>

          {hosting?.warning && (
            <div className="space-y-2 rounded-xl border border-warning/30 bg-warning/10 px-3 py-2 text-xs text-ink">
              <p>{hosting.warning}</p>
              <button
                type="button"
                disabled={!connected || busy !== null}
                onClick={() => void act("prepare", () => vercelApi.prepare(repo), "Repository prepared; pushes no longer deploy to Vercel.")}
                className="rounded-lg border border-hairline bg-canvas px-3 py-1.5 font-semibold disabled:opacity-50"
              >
                {busy === "prepare" ? "Preparing…" : "Disable automatic deployments"}
              </button>
              <p className="text-[11px] text-muted">
                Writes <code className="font-mono">vercel.json</code> with <code className="font-mono">git.deploymentEnabled: false</code>{" "}
                and removes the unused <code className="font-mono">factory-image.yml</code> workflow.
              </p>
            </div>
          )}

          <div className="space-y-2 rounded-xl border border-hairline bg-canvas p-3">
            <div className="flex flex-wrap items-end gap-2">
              <label className="min-w-0 flex-1 text-xs">
                <span className="block text-muted">Commit to deploy</span>
                <select
                  aria-label="Commit to deploy"
                  value={commit}
                  onChange={(event) => setCommit(event.target.value)}
                  className="mt-1 w-full rounded-lg border border-hairline bg-surface-soft px-2 py-1.5 font-mono"
                >
                  {commits.length === 0 ? <option value="">Load the default branch commits…</option> : null}
                  {commits.map((item) => (
                    <option key={item.sha} value={item.sha}>{item.sha.slice(0, 10)} · {item.message}</option>
                  ))}
                </select>
              </label>
              <button type="button" disabled={busy !== null} onClick={() => void loadCommits()} className="rounded-lg border border-hairline px-3 py-1.5 text-xs disabled:opacity-50">
                {busy === "commits" ? "Loading…" : "Load commits"}
              </button>
              <button
                type="button"
                disabled={!connected || busy !== null || Boolean(hosting?.warning) || (commits.length > 0 && !commit)}
                onClick={() => void act("deploy", () => vercelApi.deploy(repo, commit || undefined), "Vercel deployment requested.")}
                className="rounded-lg bg-primary px-4 py-1.5 text-xs font-semibold text-on-primary disabled:opacity-50"
              >
                {busy === "deploy" ? "Deploying…" : "Deploy to Vercel"}
              </button>
            </div>
            {hosting?.warning && <p className="text-[11px] text-warning">Prepare the repository before the first deployment.</p>}
          </div>

          {hosting?.latest && (
            <div className="flex flex-wrap items-center gap-x-4 gap-y-1 text-xs">
              <span className={`rounded-full px-2 py-0.5 font-semibold ${stateClass(hosting.latest.state)}`}>{hosting.latest.state || "requested"}</span>
              {hosting.latest.commit && <span className="font-mono text-muted">{hosting.latest.commit.slice(0, 10)}</span>}
              {hosting.latest.url && <a href={hosting.latest.url} target="_blank" rel="noreferrer" className="text-primary hover:underline">{hosting.latest.url}</a>}
              <button type="button" disabled={!connected || busy !== null} onClick={() => void act("refresh", () => vercelApi.refresh(repo), "Deployment status refreshed.")} className="ml-auto rounded-lg border border-hairline px-2.5 py-1 disabled:opacity-50">
                Refresh
              </button>
              {ACTIVE.has(hosting.latest.state ?? "") && (
                <button type="button" disabled={!connected || busy !== null} onClick={() => void act("cancel", () => vercelApi.cancel(repo), "Deployment cancelled.")} className="rounded-lg border border-hairline px-2.5 py-1 text-error disabled:opacity-50">
                  Cancel
                </button>
              )}
            </div>
          )}
          {hosting?.latest?.error && <p className="text-xs text-error">{hosting.latest.error}</p>}

          <div className="flex flex-wrap items-center gap-2">
            <button
              type="button"
              disabled={!connected || busy !== null}
              onClick={() => void act("prepare", () => vercelApi.prepare(repo), "Repository prepared; pushes no longer deploy to Vercel.")}
              title="Write git.deploymentEnabled: false to vercel.json and remove the unused factory-image.yml workflow."
              className="rounded-lg border border-hairline px-3 py-1.5 text-xs disabled:opacity-50"
            >
              {busy === "prepare" ? "Preparing…" : "Prepare repository"}
            </button>
            <button
              type="button"
              disabled={busy !== null}
              onClick={() => {
                if (!window.confirm(`Unlink ${repo} from Vercel hosting? The Vercel project itself is not deleted.`)) return;
                void act("unlink", () => vercelApi.unlink(repo), `Unlinked ${repo} from Vercel hosting.`);
              }}
              className="ml-auto rounded-lg border border-hairline px-3 py-1.5 text-xs text-error disabled:opacity-50"
            >
              Unlink project
            </button>
          </div>
        </div>
      )}
    </section>
  );
}
