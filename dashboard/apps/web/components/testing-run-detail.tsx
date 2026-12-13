"use client";
/* eslint-disable @next/next/no-img-element -- bulk artifacts bypass Next.js image optimization (ADR 0199). */

import Link from "next/link";
import { useRouter } from "next/navigation";
import { useEffect, useState } from "react";
import { ConfirmDialog, type ConfirmOptions } from "@/components/confirm-dialog";
import { deleteRun, getRun, getWritingModelOptions } from "@/lib/dashboard/testing/api";
import { durationForRun, formatDuration, isActiveStatus, outcomeLabel, selectionLabel, stageRows } from "@/lib/dashboard/testing/view-model";
import { hostDirectUrl } from "@/lib/host-direct";
import type { WritingModelOption } from "@dashboard/types";
import type { TestRun, TestingSelection } from "@/lib/dashboard/testing/types";

const button = "rounded-lg border border-hairline px-3 py-2 text-sm font-medium focus-visible:outline-2 focus-visible:outline-offset-2 focus-visible:outline-primary";
const artifactPath = (id: string, name: string) => `/api/testing/runs/${encodeURIComponent(id)}/artifacts/${name.split("/").map(encodeURIComponent).join("/")}`;

/** Mint one short-lived grant for an artifact, so a Vercel page never proxies its bytes. */
function useArtifactUrl(id: string, name: string): string | null {
  const [url, setUrl] = useState<string | null>(null);
  useEffect(() => {
    const controller = new AbortController();
    hostDirectUrl(artifactPath(id, name), "GET", controller.signal).then(setUrl, () => setUrl(null));
    return () => controller.abort();
  }, [id, name]);
  return url;
}

function ArtifactLink({ id, name }: { id: string; name: string }) {
  const url = useArtifactUrl(id, name);
  return url ? <a className="underline" href={url}>{name}</a> : <span className="text-muted">{name}…</span>;
}

function ArtifactImage({ id, name }: { id: string; name: string }) {
  const url = useArtifactUrl(id, name);
  if (!url) return <p className="text-sm text-muted">{name} is loading…</p>;
  return <img width={1280} height={720} className="h-auto max-w-full rounded-lg border border-hairline" src={url} alt={name.includes("desktop") ? "Desktop screenshot captured during the test run" : "Mobile screenshot captured during the test run"} />;
}

const date = (value?: string | null) => value ? new Date(value).toLocaleString() : "—";
function printable(value: unknown): string { return value == null ? "—" : typeof value === "string" ? value : JSON.stringify(value); }
function Definition({ title, value }: { title: string; value: unknown }) { return <div><dt className="font-medium">{title}</dt><dd className="break-words text-sm text-muted">{printable(value)}</dd></div>; }
function External({ href, children }: { href?: unknown; children: string }) { return typeof href === "string" && /^https?:\/\//.test(href) ? <a className="underline" href={href} target="_blank" rel="noopener noreferrer">{children}</a> : <span>{children}</span>; }

export default function TestingRunDetail({ id }: { id: string }) {
  const router = useRouter();
  const [run, setRun] = useState<TestRun | null>(null);
  const [writingOptions, setWritingOptions] = useState<WritingModelOption[]>([]);
  const [error, setError] = useState("");
  const [deleting, setDeleting] = useState(false);
  const [confirm, setConfirm] = useState<ConfirmOptions | null>(null);
  useEffect(() => { let mounted = true; let timer: ReturnType<typeof setTimeout> | undefined; void getWritingModelOptions().then((options) => { if (mounted) setWritingOptions(options); }).catch(() => undefined); const load = async () => { try { const next = await getRun(id); if (!mounted) return; setRun(next); setError(""); if (isActiveStatus(next.status)) timer = setTimeout(load, 3000); } catch (e) { if (mounted) setError(e instanceof Error ? e.message : String(e)); } }; void load(); return () => { mounted = false; if (timer) clearTimeout(timer); }; }, [id]);
  const videoUrl = useArtifactUrl(id, "video.mp4");
  async function remove() { setDeleting(true); try { await deleteRun(id); router.push("/testing"); } catch (e) { setError(e instanceof Error ? e.message : String(e)); setDeleting(false); setConfirm(null); } }
  if (!run) return <main className="mx-auto max-w-6xl space-y-4 px-4 py-5 sm:px-6"><Link href="/testing" className="underline">Back to Testing</Link><p role={error ? "alert" : "status"}>{error || "Loading test report…"}</p></main>;
  const report = run.report;
  const files = run.artifacts ?? report?.artifacts ?? [];
  const has = (name: string) => files.includes(name);
  const fixture = report?.fixture ?? {};
  const runtime = report?.runtime ?? {};
  const links = [
    ["repository", fixture.repository_url ?? fixture.repository],
    ["issue", fixture.issue_url ?? report?.issue?.url],
    ["pull request", fixture.pull_request_url ?? report?.implementation?.pr_url],
    ["comment", fixture.comment_url ?? report?.implementation?.comment_url],
  ] as const;
  const reportSelection = report?.selection ?? (report?.model as TestingSelection | null | undefined);
  const children = report?.delegated_children ?? report?.implementation?.subagent_threads;
  const childSummary = Array.isArray(children)
    ? children.length
      ? children.map((child) => `${child.provider ?? "child"} · ${child.model ?? "unknown"}`).join("; ")
      : "none"
    : children;
  const mainBefore = fixture.main_before ?? fixture.fixture_main_before;
  const mainAfter = fixture.main_after ?? fixture.fixture_main_after;
  return <main className="mx-auto w-full max-w-6xl space-y-5 px-4 py-5 sm:px-6">
    <header className="flex flex-wrap items-start justify-between gap-3"><div><Link href="/testing" className="text-sm underline">← Testing</Link><h1 className="mt-2 text-2xl font-bold">{run.suite} report</h1><p className="text-sm text-muted">{outcomeLabel(run.status, report?.failures?.map((failure) => failure.kind))} · {run.id}</p></div>{!isActiveStatus(run.status) && <button className={button} disabled={deleting} onClick={() => setConfirm({ title: "Delete test report?", message: "This deletes the run history and its own saved artifacts.", confirmLabel: "Delete report", destructive: true })}>Delete</button>}</header>
    {error && <p role="alert" className="break-words text-sm text-error">{error}</p>}
    <section className="rounded-xl border border-hairline bg-surface-soft p-4"><h2 className="mb-3 text-lg font-semibold">Run details</h2><dl className="grid min-w-0 gap-3 sm:grid-cols-2 lg:grid-cols-3"><Definition title="Started" value={date(report?.started_at ?? run.started_at ?? run.created_at)} /><Definition title="Finished" value={date(report?.finished_at ?? run.finished_at)} /><Definition title="Duration" value={durationForRun(run)} /><Definition title="Model selection" value={selectionLabel(run.selection, writingOptions)} /><Definition title="Revision" value={report?.revision} /><Definition title="Runtime mode" value={runtime.mode} /><Definition title="Automation base image" value={runtime.automation_base_image_id} /><Definition title="Testing runner image" value={runtime.testing_runner_image_id} /></dl></section>
    <section className="space-y-3 rounded-xl border border-hairline bg-surface-soft p-4"><h2 className="text-lg font-semibold">Browser recording</h2>{has("video.mp4") ? <video className="w-full rounded-lg" controls preload="metadata" src={videoUrl ?? undefined} /> : <p className="text-sm">No video: {report?.recording?.status ?? "recording status unavailable"}{report?.recording?.reason ? ` — ${report.recording.reason}` : ""}</p>}
      <div className="grid min-w-0 gap-4 md:grid-cols-2">{(["screenshots/desktop.png", "screenshots/mobile.png"] as const).map((name) => has(name) && <figure key={name} className="min-w-0"><ArtifactImage id={id} name={name} /><figcaption className="mt-1 text-sm text-muted">{name}</figcaption></figure>)}</div>
    </section>
    <section className="space-y-2 rounded-xl border border-hairline bg-surface-soft p-4"><h2 className="text-lg font-semibold">Stages</h2><div className="max-w-full overflow-x-auto"><table className="w-full min-w-[42rem] text-left text-sm"><thead><tr><th className="p-2">ID</th><th className="p-2">Label</th><th className="p-2">Status</th><th className="p-2">Duration</th><th className="p-2">Message</th></tr></thead><tbody>{stageRows({ ...run, stages: report?.stages?.length ? report.stages : run.stages }).map((stage) => <tr key={stage.id} className="border-t border-hairline"><td className="p-2">{stage.id}</td><td className="p-2">{stage.label}</td><td className="p-2">{stage.status}</td><td className="p-2">{formatDuration(stage.duration_ms)}</td><td className="max-w-sm break-words p-2">{stage.message ?? (stage.id === run.stage ? run.stage_message : "—")}</td></tr>)}</tbody></table></div></section>
    <section className="space-y-3 rounded-xl border border-hairline bg-surface-soft p-4"><h2 className="text-lg font-semibold">Failures</h2>{!report?.failures?.length && <p className="text-sm text-muted">No failures reported.</p>}{(["infrastructure", "behavior"] as const).map((kind) => { const list = report?.failures?.filter((item) => item.kind === kind) ?? []; return list.length > 0 && <div key={kind}><h3 className="font-medium">{kind === "behavior" ? "Behaviour" : "Infrastructure"}</h3><ul className="list-disc pl-5 text-sm">{list.map((failure, index) => <li key={`${failure.stage}-${index}`}>{failure.stage}: {failure.reason}</li>)}</ul></div>; })}</section>
    <section className="space-y-3 rounded-xl border border-hairline bg-surface-soft p-4"><h2 className="text-lg font-semibold">Evidence</h2><dl className="grid min-w-0 gap-3 sm:grid-cols-2"><Definition title="Model" value={reportSelection ? selectionLabel(reportSelection, writingOptions) : undefined} /><Definition title="Delegated children" value={childSummary} /><Definition title="Independent verification" value={report?.independent_verification} /><Definition title="Reload evidence" value={report?.reload} /><Definition title="Cleanup outcome" value={report?.cleanup?.status ?? report?.cleanup} /><Definition title="Service logs" value={(report?.service_logs as { status?: string } | undefined)?.status ?? report?.service_logs} /><Definition title="Fixture main before" value={mainBefore} /><Definition title="Fixture main after" value={mainAfter} /></dl><p className="flex flex-wrap gap-3 text-sm">{links.map(([key, value]) => <span key={key}><strong>{key}: </strong><External href={typeof value === "string" ? value : (value as { url?: string } | undefined)?.url}>{String(typeof value === "string" ? value : (value as { url?: string } | undefined)?.url ?? "not available")}</External></span>)}</p></section>
    <section className="rounded-xl border border-hairline bg-surface-soft p-4"><h2 className="mb-2 text-lg font-semibold">Files</h2><ul className="flex flex-wrap gap-x-4 gap-y-2 text-sm">{["logs/harness.log", "report.json"].map((name) => has(name) && <li key={name}><ArtifactLink id={id} name={name} /></li>)}</ul></section>
    <ConfirmDialog options={confirm} onCancel={() => setConfirm(null)} onConfirm={() => void remove()} />
  </main>;
}
