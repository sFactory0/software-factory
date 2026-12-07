"use client";

import { useEffect, useId, useRef, useState } from "react";
import { ChevronDown, LoaderCircle, RotateCcw, RefreshCw, ZoomIn, ZoomOut } from "lucide-react";
import { useAutomationGraph } from "@/hooks/use-dashboard";
import { cycleLabels, type DependencyGraph } from "@/lib/dashboard/automation-dependency-graph";

const card = "rounded-2xl border border-hairline bg-surface-card p-4 shadow-sm";
const button = "inline-flex items-center justify-center gap-2 rounded-lg border border-hairline bg-canvas px-3 py-2 text-sm font-medium hover:bg-surface-soft disabled:cursor-not-allowed disabled:opacity-45";
const iconButton = "inline-flex h-8 w-8 items-center justify-center rounded-lg border border-hairline bg-canvas text-ink hover:bg-surface-soft";

function refreshedAt(value: string) {
  if (!value || Number.isNaN(new Date(value).getTime())) return "Unknown";
  return `${new Intl.DateTimeFormat("en-US", {
    timeZone: "UTC",
    dateStyle: "medium",
    timeStyle: "short",
  }).format(new Date(value))} UTC`;
}

function DependencyDiagram({ graph }: { graph: DependencyGraph }) {
  const host = useRef<HTMLDivElement | null>(null);
  const rawId = useId();
  const id = `issue-graph-${rawId.replace(/[^a-zA-Z0-9_-]/g, "")}`;
  const [renderError, setRenderError] = useState("");
  const [scale, setScale] = useState(1);
  const [offset, setOffset] = useState({ x: 0, y: 0 });
  const drag = useRef<{ x: number; y: number; originX: number; originY: number } | null>(null);

  useEffect(() => {
    let cancelled = false;
    void (async () => {
      try {
        const mermaid = (await import("mermaid")).default;
        mermaid.initialize({
          startOnLoad: false,
          securityLevel: "loose",
          htmlLabels: true,
          flowchart: { useMaxWidth: true, curve: "basis" },
        });
        const { svg } = await mermaid.render(id, graph.mermaid);
        if (!cancelled && host.current) {
          host.current.innerHTML = svg;
          setRenderError("");
        }
      } catch {
        if (!cancelled) setRenderError("The dependency diagram could not be rendered.");
      }
    })();
    return () => {
      cancelled = true;
    };
  }, [graph.mermaid, id]);

  useEffect(() => {
    const target = host.current?.parentElement;
    if (!target) return;
    const onWheel = (event: WheelEvent) => {
      event.preventDefault();
      setScale((current) => Math.min(3, Math.max(0.3, current + (event.deltaY > 0 ? -0.1 : 0.1))));
    };
    target.addEventListener("wheel", onWheel, { passive: false });
    return () => target.removeEventListener("wheel", onWheel);
  }, []);

  const reset = () => {
    setScale(1);
    setOffset({ x: 0, y: 0 });
  };

  return <div className="relative overflow-hidden rounded-xl border border-hairline bg-canvas">
    <div className="absolute right-2 top-2 z-10 flex gap-1">
      <button type="button" className={iconButton} aria-label="Zoom in" onClick={() => setScale((value) => Math.min(3, value + 0.2))}><ZoomIn className="h-4 w-4" /></button>
      <button type="button" className={iconButton} aria-label="Zoom out" onClick={() => setScale((value) => Math.max(0.3, value - 0.2))}><ZoomOut className="h-4 w-4" /></button>
      <button type="button" className={iconButton} aria-label="Reset diagram view" onClick={reset}><RotateCcw className="h-4 w-4" /></button>
    </div>
    <div
      className="min-h-[18rem] cursor-grab touch-none active:cursor-grabbing"
      onPointerDown={(event) => {
        drag.current = { x: event.clientX, y: event.clientY, originX: offset.x, originY: offset.y };
        event.currentTarget.setPointerCapture(event.pointerId);
      }}
      onPointerMove={(event) => {
        if (!drag.current) return;
        setOffset({
          x: drag.current.originX + event.clientX - drag.current.x,
          y: drag.current.originY + event.clientY - drag.current.y,
        });
      }}
      onPointerUp={() => {
        drag.current = null;
      }}
      onPointerCancel={() => {
        drag.current = null;
      }}
    >
      <div
        ref={host}
        className="origin-top-left p-4"
        style={{ transform: `translate(${offset.x}px, ${offset.y}px) scale(${scale})` }}
      />
    </div>
    {renderError && <p role="alert" className="border-t border-hairline p-3 text-sm text-error">{renderError}</p>}
  </div>;
}

export default function AutomationDependencyGraph({ repo }: { repo: string }) {
  const graphModule = useAutomationGraph();
  const { graph, loading, refreshing, error } = graphModule;
  const [open, setOpen] = useState(true);
  const load = graphModule.load;

  useEffect(() => {
    if (repo) void load(repo);
  }, [repo, load]);

  const cycles = graph ? cycleLabels(graph) : [];
  const busy = loading || refreshing;

  return <section className={card} aria-label="Issue dependency graph">
    <div className="flex flex-wrap items-start justify-between gap-3">
      <button type="button" className="flex items-start gap-2 text-left" aria-expanded={open} onClick={() => setOpen((value) => !value)}>
        <ChevronDown className={`mt-1 h-4 w-4 transition-transform ${open ? "rotate-180" : ""}`} />
        <span><span className="block text-lg font-semibold">Issue dependency graph</span><span className="mt-1 block text-xs text-muted">Every open issue in this repository, with its native GitHub blocking relationships.</span></span>
      </button>
      <button type="button" className={button} disabled={!repo || busy} onClick={() => void graphModule.refresh()}>
        {refreshing ? <LoaderCircle className="h-4 w-4 animate-spin" /> : <RefreshCw className="h-4 w-4" />}
        {refreshing ? "Refreshing…" : "Refresh graph"}
      </button>
    </div>

    {open && <div className="mt-4 space-y-3">
      <div className="flex flex-wrap items-center gap-x-4 gap-y-1 text-xs text-muted">
        <span>{graph ? `Refreshed ${refreshedAt(graph.refreshed_at)}` : "Never refreshed"}</span>
        {graph && <span>{graph.open_issues} open {graph.open_issues === 1 ? "issue" : "issues"}</span>}
        <span>Dependency status here is not execution readiness.</span>
      </div>

      {!repo && <p className="text-sm text-muted">Choose a repository to see its saved dependency graph.</p>}
      {repo && loading && <p role="status" className="flex items-center gap-2 text-sm text-muted"><LoaderCircle className="h-4 w-4 animate-spin" />Loading the saved graph…</p>}
      {repo && !loading && !graph && !error && <p className="text-sm text-muted">No saved graph—click Refresh.</p>}
      {graph && graph.open_issues === 0 && <p className="rounded-lg border border-hairline bg-canvas p-3 text-sm text-muted">No open issues in {graph.repo}, so the saved graph is empty.</p>}
      {graph && graph.open_issues > 0 && <DependencyDiagram graph={graph} />}

      <ul className="flex flex-wrap gap-x-4 gap-y-1 text-xs text-muted">
        <li>Arrow: blocker → dependent (#10 blocks #20).</li>
        <li>Dashed node: closed issue or another repository.</li>
        <li>Amber node or edge: dependency cycle.</li>
        <li>Node footer: <code>ready-for-agent</code> label and open-blocker status, not run readiness.</li>
      </ul>

      {cycles.length > 0 && <p role="alert" className="rounded-lg border border-warning/40 bg-warning/5 p-3 text-sm text-warning">Dependency cycle preserved: {cycles.join("; ")}. GitHub relationships were not changed.</p>}
      {error && <p role="alert" className="rounded-lg border border-error/40 bg-error/5 p-3 text-sm text-error">{error}{graph ? ` Showing the last successful refresh from ${refreshedAt(graph.refreshed_at)}.` : ""}</p>}
    </div>}
  </section>;
}
