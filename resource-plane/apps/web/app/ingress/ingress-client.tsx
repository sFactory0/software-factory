"use client";

import { useState } from "react";
import {
	RefreshCw,
	Network,
	FileCode2,
	Activity,
	AlertTriangle,
	CheckCircle2,
	Copy,
	Check,
	Terminal,
} from "lucide-react";
import {
	createRawConfFileFn,
	deleteRawConfFileFn,
	deleteStructuredRouteFn,
	getIngressSnapshotFn,
	reloadIngressFn,
	saveRawConfFileFn,
	saveStructuredRouteFn,
	validateIngressFn,
} from "@/app/actions";
import { IngressDiagnosticsPanel } from "@/components/ingress/IngressDiagnosticsPanel";
import { RawEditorPanel } from "@/components/ingress/RawEditorPanel";
import { StructuredRoutesPanel } from "@/components/ingress/StructuredRoutesPanel";
import type {
	CreateRawConfFileInput,
	DeleteConfFileInput,
	IngressMutationResult,
	IngressSnapshot,
	SaveRawConfFileInput,
	SaveStructuredRouteInput,
} from "@/services/ingress/_types";

type TabId = "routes" | "raw" | "diagnostics";

export default function IngressClient({
	initialSnapshot,
}: {
	initialSnapshot: IngressSnapshot;
}) {
	const [snapshot, setSnapshot] = useState<IngressSnapshot>(initialSnapshot);
	const [activeTab, setActiveTab] = useState<TabId>("routes");
	const [selectedRawPath, setSelectedRawPath] = useState<string | null>(
		initialSnapshot.files[0]?.relPath ?? null,
	);
	const [refreshing, setRefreshing] = useState(false);
	const [banner, setBanner] = useState<{ ok: boolean; message: string } | null>(
		null,
	);
	const [backupReminder, setBackupReminder] = useState(false);
	const [copiedBackupCmd, setCopiedBackupCmd] = useState(false);

	const refreshSnapshot = async () => {
		setRefreshing(true);
		try {
			const next = await getIngressSnapshotFn();
			setSnapshot(next);
			if (
				selectedRawPath &&
				!next.files.some((f) => f.relPath === selectedRawPath)
			) {
				setSelectedRawPath(next.files[0]?.relPath ?? null);
			}
		} finally {
			setRefreshing(false);
		}
	};

	const handleMutationResult = async (res: IngressMutationResult) => {
		if (res.success) {
			setBanner({ ok: true, message: res.message });
			if (res.backupReminder) {
				setBackupReminder(true);
			}
			await refreshSnapshot();
		} else if (!res.rolledBack) {
			setBanner({ ok: false, message: res.message });
		}
		return res;
	};

	const handleSaveRoute = async (input: SaveStructuredRouteInput) =>
		handleMutationResult(await saveStructuredRouteFn(input));

	const handleDeleteRoute = async (relPath: string) =>
		handleMutationResult(await deleteStructuredRouteFn(relPath));

	const handleSaveRaw = async (input: SaveRawConfFileInput) =>
		handleMutationResult(await saveRawConfFileFn(input));

	const handleCreateRaw = async (input: CreateRawConfFileInput) =>
		handleMutationResult(await createRawConfFileFn(input));

	const handleDeleteRaw = async (input: DeleteConfFileInput) =>
		handleMutationResult(await deleteRawConfFileFn(input));

	const handleReload = async () => handleMutationResult(await reloadIngressFn());

	const openInRawEditor = (relPath: string) => {
		setSelectedRawPath(relPath);
		setActiveTab("raw");
	};

	const copyBackupCmd = async () => {
		try {
			await navigator.clipboard.writeText("modal-sandbox infra caddy backup");
			setCopiedBackupCmd(true);
			setTimeout(() => setCopiedBackupCmd(false), 2000);
		} catch {
			// ignore clipboard error
		}
	};

	return (
		<main className="page-wrap px-4 pb-16 pt-8 space-y-6">
			{/* Page Header */}
			<div className="flex flex-col gap-4 sm:flex-row sm:items-center sm:justify-between">
				<div>
					<div className="flex items-center gap-2 mb-1.5">
						<span className="island-kicker">Factory Host</span>
						<span className="h-1.5 w-1.5 rounded-full bg-[#00e599]" />
						<span className="text-xs text-[var(--sea-ink-soft)] font-medium">
							Host Ingress Proxy (Caddy)
						</span>
					</div>
					<h1 className="display-title text-3xl sm:text-4xl font-bold tracking-tight text-[var(--sea-ink)] m-0">
						Host Ingress Proxy (Caddy)
					</h1>
					<p className="mt-1 text-sm text-[var(--sea-ink-soft)] max-w-2xl m-0">
						Inspect live Caddy diagnostics, manage custom reverse-proxy routes,
						and edit configuration files under{" "}
						<code>{snapshot.caddyDir}/conf</code> with automatic validation and
						rollback.
					</p>
				</div>

				<button
					type="button"
					disabled={refreshing}
					onClick={() => void refreshSnapshot()}
					className="inline-flex items-center justify-center gap-2 rounded-xl border border-[var(--line)] bg-[var(--surface-strong)] px-4 py-2 text-xs font-bold text-[var(--sea-ink)] hover:border-[#00e599]/60 disabled:opacity-50 cursor-pointer flex-shrink-0"
				>
					<RefreshCw className={`h-3.5 w-3.5 ${refreshing ? "animate-spin" : ""}`} />
					Refresh State
				</button>
			</div>

			{/* Explicit Local/Unbootstrapped State */}
			{!snapshot.detected ? (
				<div
					data-testid="caddy-not-detected"
					className="island-shell rounded-2xl p-8 sm:p-10 space-y-4 border border-[var(--line)]"
				>
					<div className="inline-flex h-12 w-12 items-center justify-center rounded-2xl bg-[var(--chip-bg)] border border-[var(--chip-line)] text-[var(--sea-ink-soft)]">
						<Network className="h-6 w-6" />
					</div>
					<div className="space-y-1.5">
						<h2 className="text-xl font-bold text-[var(--sea-ink)] m-0">
							Host Ingress Proxy not detected
						</h2>
						<p className="text-sm text-[var(--sea-ink-soft)] m-0 max-w-2xl">
							No Caddy configuration was found at{" "}
							<code>{snapshot.caddyDir}</code>. Local development never
							auto-spawns a Caddy container.
						</p>
					</div>
					<div className="rounded-xl border border-[var(--line)] bg-[var(--surface-strong)] p-4 text-xs text-[var(--sea-ink-soft)] space-y-2">
						<div className="font-bold text-[var(--sea-ink)] flex items-center gap-1.5">
							<Terminal className="h-3.5 w-3.5" />
							Next Steps
						</div>
						<ul className="m-0 pl-4 space-y-1">
							<li>
								On a fresh <strong>Factory Host</strong>, bootstrap Caddy from
								the CLI:{" "}
								<code>modal-sandbox infra caddy --bootstrap --wildcard</code>
							</li>
							<li>
								For local UI testing against a sample directory, set{" "}
								<code>CADDY_DIR=/path/to/caddy</code> and{" "}
								<code>CADDY_CONTAINER_NAME</code> in your environment.
							</li>
						</ul>
					</div>
				</div>
			) : (
				<>
					{/* Pending Recovery Lockout Banner */}
					{snapshot.pendingRecoveryNotice && (
						<div
							data-testid="pending-recovery-banner"
							className="rounded-2xl border border-amber-500/40 bg-amber-500/12 p-4 text-xs text-amber-800 dark:text-amber-200 flex items-start gap-3"
						>
							<AlertTriangle className="h-4 w-4 flex-shrink-0 mt-0.5" />
							<div>
								<div className="font-bold">CLI Recovery Pending</div>
								<p className="m-0 mt-0.5">{snapshot.pendingRecoveryNotice}</p>
							</div>
						</div>
					)}

					{/* Invalid Live Config Warning */}
					{snapshot.validation && !snapshot.validation.valid && (
						<div className="rounded-2xl border border-rose-500/40 bg-rose-500/10 p-4 text-xs text-rose-500 space-y-1">
							<div className="font-bold flex items-center gap-2">
								<AlertTriangle className="h-4 w-4" />
								Active Caddy Configuration Validation Error
							</div>
							<pre className="m-0 whitespace-pre-wrap font-mono text-[11px] bg-black/20 rounded-lg p-2.5 overflow-x-auto">
								{snapshot.validation.message}
							</pre>
						</div>
					)}

					{/* Post-Edit Backup Reminder */}
					{backupReminder && (
						<div
							data-testid="caddy-backup-reminder"
							className="rounded-2xl border border-sky-500/35 bg-sky-500/10 p-4 text-xs text-sky-800 dark:text-sky-200 flex flex-col sm:flex-row sm:items-center sm:justify-between gap-3"
						>
							<div>
								<div className="font-bold">
									Local Factory Host changes applied
								</div>
								<p className="m-0 mt-0.5">
									To persist these updates into the{" "}
									<strong>Central Config Store</strong> (
									<code>config/caddy/</code>), run{" "}
									<code>modal-sandbox infra caddy backup</code> from an
									authorized workstation.
								</p>
							</div>
							<button
								type="button"
								onClick={() => void copyBackupCmd()}
								className="inline-flex items-center gap-1.5 rounded-xl border border-sky-500/35 bg-[var(--surface-strong)] px-3 py-1.5 font-mono text-[11px] font-semibold text-[var(--sea-ink)] hover:border-[#00e599]/60 cursor-pointer flex-shrink-0"
							>
								{copiedBackupCmd ? (
									<Check className="h-3.5 w-3.5 text-emerald-500" />
								) : (
									<Copy className="h-3.5 w-3.5" />
								)}
								{copiedBackupCmd ? "Copied!" : "modal-sandbox infra caddy backup"}
							</button>
						</div>
					)}

					{/* Transient Operation Result Banner */}
					{banner && (
						<div
							className={`rounded-2xl border p-3.5 text-xs font-semibold flex items-center justify-between gap-2 ${
								banner.ok
									? "border-emerald-500/35 bg-emerald-500/10 text-emerald-700 dark:text-emerald-300"
									: "border-rose-500/35 bg-rose-500/10 text-rose-500"
							}`}
						>
							<span className="inline-flex items-center gap-2">
								{banner.ok ? (
									<CheckCircle2 className="h-4 w-4 flex-shrink-0" />
								) : (
									<AlertTriangle className="h-4 w-4 flex-shrink-0" />
								)}
								{banner.message}
							</span>
							<button
								type="button"
								onClick={() => setBanner(null)}
								className="text-xs opacity-70 hover:opacity-100 cursor-pointer"
							>
								Dismiss
							</button>
						</div>
					)}

					{/* Tabs */}
					<div className="flex border-b border-[var(--line)] gap-1 overflow-x-auto">
						{(
							[
								{
									id: "routes",
									label: "Routes",
									count: snapshot.routes.length,
									Icon: Network,
								},
								{
									id: "raw",
									label: "Raw Editor",
									count: snapshot.files.length,
									Icon: FileCode2,
								},
								{
									id: "diagnostics",
									label: "Diagnostics & Logs",
									count: null,
									Icon: Activity,
								},
							] as const
						).map(({ id, label, count, Icon }) => {
							const active = activeTab === id;
							return (
								<button
									key={id}
									type="button"
									onClick={() => setActiveTab(id)}
									className={`flex items-center gap-2 border-b-2 px-4 py-3 text-sm font-semibold transition-all whitespace-nowrap cursor-pointer ${
										active
											? "border-[#00e599] text-[var(--sea-ink)] bg-[rgba(0,229,153,0.06)] rounded-t-lg"
											: "border-transparent text-[var(--sea-ink-soft)] hover:text-[var(--sea-ink)] hover:border-[var(--line)]"
									}`}
								>
									<Icon className={`h-4 w-4 ${active ? "text-[#00e599]" : ""}`} />
									<span>{label}</span>
									{count !== null && (
										<span
											className={`ml-1 rounded-full px-2 py-0.5 text-xs font-mono font-bold ${
												active
													? "bg-[#00e599] text-[#0a1418]"
													: "bg-[var(--chip-bg)] border border-[var(--chip-line)] text-[var(--sea-ink-soft)]"
											}`}
										>
											{count}
										</span>
									)}
								</button>
							);
						})}
					</div>

					{/* Tab Body */}
					{activeTab === "routes" && (
						<StructuredRoutesPanel
							routes={snapshot.routes}
							wildcardSite={snapshot.wildcardSite}
							upstreamCandidates={snapshot.upstreamCandidates}
							containerRunning={snapshot.diagnostics.containerRunning}
							pendingRecovery={snapshot.diagnostics.pendingRecovery}
							onSaveRoute={handleSaveRoute}
							onDeleteRoute={handleDeleteRoute}
							onOpenRawFile={openInRawEditor}
						/>
					)}

					{activeTab === "raw" && (
						<RawEditorPanel
							files={snapshot.files}
							selectedRelPath={selectedRawPath}
							onSelectRelPath={setSelectedRawPath}
							containerRunning={snapshot.diagnostics.containerRunning}
							pendingRecovery={snapshot.diagnostics.pendingRecovery}
							onSaveFile={handleSaveRaw}
							onCreateFile={handleCreateRaw}
							onDeleteFile={handleDeleteRaw}
						/>
					)}

					{activeTab === "diagnostics" && (
						<IngressDiagnosticsPanel
							diagnostics={snapshot.diagnostics}
							validation={snapshot.validation}
							onValidate={validateIngressFn}
							onReload={handleReload}
							onRefresh={refreshSnapshot}
						/>
					)}
				</>
			)}
		</main>
	);
}
