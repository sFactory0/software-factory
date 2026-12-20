"use client";

import { useEffect, useState, useId } from "react";
import {
	FileText,
	Plus,
	Save,
	Trash2,
	RotateCcw,
	AlertTriangle,
	ShieldAlert,
	Loader2,
	X,
} from "lucide-react";
import { HydratedButton } from "@/components/HydratedButton";
import { DEFAULT_CADDY_DIR } from "@/lib/runtime-constants";
import { OriginBadge } from "./OriginBadge";
import type {
	CaddyConfFile,
	CreateRawConfFileInput,
	DeleteConfFileInput,
	IngressMutationResult,
	SaveRawConfFileInput,
} from "@/services/ingress/_types";

export interface RawEditorPanelProps {
	files: CaddyConfFile[];
	selectedRelPath: string | null;
	onSelectRelPath: (relPath: string) => void;
	containerRunning: boolean;
	pendingRecovery: boolean;
	onSaveFile: (input: SaveRawConfFileInput) => Promise<IngressMutationResult>;
	onCreateFile: (input: CreateRawConfFileInput) => Promise<IngressMutationResult>;
	onDeleteFile: (input: DeleteConfFileInput) => Promise<IngressMutationResult>;
}

const SITES_IMPORT_RE =
	/^\s*import\s+(?:\/etc\/caddy\/)?sites\/\*\.caddy(?:\s*(?:#.*)?)?$/m;

export function RawEditorPanel({
	files,
	selectedRelPath,
	onSelectRelPath,
	containerRunning,
	pendingRecovery,
	onSaveFile,
	onCreateFile,
	onDeleteFile,
}: RawEditorPanelProps) {
	const activeFile =
		files.find((f) => f.relPath === selectedRelPath) ?? files[0] ?? null;

	const [draft, setDraft] = useState(activeFile?.content ?? "");
	const [confirmProtected, setConfirmProtected] = useState(false);
	const [saving, setSaving] = useState(false);
	const [deleting, setDeleting] = useState(false);
	const [saveError, setSaveError] = useState<string | null>(null);
	const [saveErrorDetail, setSaveErrorDetail] = useState<string | null>(null);

	// New file modal
	const [isNewModalOpen, setIsNewModalOpen] = useState(false);
	const [newRelPath, setNewRelPath] = useState("conf/sites/custom.caddy");
	const [newContent, setNewContent] = useState(
		"example.com {\n\treverse_proxy app:3000\n}\n",
	);
	const [creating, setCreating] = useState(false);
	const [newError, setNewError] = useState<string | null>(null);
	const [newErrorDetail, setNewErrorDetail] = useState<string | null>(null);

	const newPathId = useId();
	const newContentId = useId();

	useEffect(() => {
		if (activeFile) {
			setDraft(activeFile.content);
			setConfirmProtected(false);
			setSaveError(null);
			setSaveErrorDetail(null);
		}
	}, [activeFile?.relPath, activeFile?.content]);

	const isDirty = Boolean(activeFile && draft !== activeFile.content);
	const mutationsBlocked = pendingRecovery || !containerRunning;

	const hasSitesFiles = files.some(
		(f) => f.relPath.startsWith("conf/sites/") && f.relPath.endsWith(".caddy"),
	);
	const caddyfileMissingImport =
		activeFile?.relPath === "conf/Caddyfile" &&
		hasSitesFiles &&
		!SITES_IMPORT_RE.test(draft);

	const needsProtectionConfirmation = Boolean(
		activeFile &&
			((activeFile.origin === "factory_core" &&
				activeFile.relPath !== "conf/Caddyfile") ||
				caddyfileMissingImport),
	);

	const handleSelect = (relPath: string) => {
		if (relPath === activeFile?.relPath) return;
		if (
			isDirty &&
			typeof window !== "undefined" &&
			!window.confirm(`Discard unsaved changes in ${activeFile?.relPath}?`)
		) {
			return;
		}
		onSelectRelPath(relPath);
	};

	const handleSave = async () => {
		if (!activeFile) return;
		setSaving(true);
		setSaveError(null);
		setSaveErrorDetail(null);
		try {
			const res = await onSaveFile({
				relPath: activeFile.relPath,
				content: draft,
				confirmProtected,
			});
			if (!res.success) {
				setSaveError(res.message);
				setSaveErrorDetail(res.errorDetail ?? null);
			}
		} finally {
			setSaving(false);
		}
	};

	const handleDelete = async () => {
		if (!activeFile || !activeFile.canDelete) return;
		if (
			typeof window !== "undefined" &&
			!window.confirm(
				`Delete ${activeFile.relPath} and reload Caddy? This removes all routes inside this file.`,
			)
		) {
			return;
		}
		setDeleting(true);
		setSaveError(null);
		setSaveErrorDetail(null);
		try {
			const res = await onDeleteFile({
				relPath: activeFile.relPath,
				confirmProtected,
			});
			if (!res.success) {
				setSaveError(res.message);
				setSaveErrorDetail(res.errorDetail ?? null);
			}
		} finally {
			setDeleting(false);
		}
	};

	const handleCreateFile = async (e: React.FormEvent) => {
		e.preventDefault();
		setCreating(true);
		setNewError(null);
		setNewErrorDetail(null);
		try {
			const res = await onCreateFile({
				relPath: newRelPath.trim(),
				content: newContent,
			});
			if (!res.success) {
				setNewError(res.message);
				setNewErrorDetail(res.errorDetail ?? null);
				return;
			}
			setIsNewModalOpen(false);
			if (res.relPath) {
				onSelectRelPath(res.relPath);
			}
		} finally {
			setCreating(false);
		}
	};

	return (
		<div className="grid grid-cols-1 lg:grid-cols-12 gap-5">
			{/* File Tree Sidebar */}
			<aside className="lg:col-span-4 island-shell rounded-2xl p-4 space-y-3 h-fit">
				<div className="flex items-center justify-between gap-2 pb-3 border-b border-[var(--line)]">
					<div>
						<h3 className="text-sm font-bold text-[var(--sea-ink)] m-0">
							Configuration Files
						</h3>
						<p className="text-[11px] text-[var(--sea-ink-soft)] m-0">
							<code>{DEFAULT_CADDY_DIR}/conf/</code>
						</p>
					</div>
					<HydratedButton
						disabled={mutationsBlocked}
						onClick={() => {
							setNewError(null);
							setNewErrorDetail(null);
							setIsNewModalOpen(true);
						}}
						className="inline-flex items-center gap-1 rounded-xl bg-[#00e599] px-3 py-1.5 text-xs font-bold text-[#0a1418] hover:bg-[#00c985] disabled:opacity-50"
					>
						<Plus className="h-3.5 w-3.5" />
						New File
					</HydratedButton>
				</div>

				<div className="space-y-1.5 max-h-[540px] overflow-y-auto pr-1">
					{files.map((file) => {
						const selected = file.relPath === activeFile?.relPath;
						return (
							<button
								key={file.relPath}
								type="button"
								onClick={() => handleSelect(file.relPath)}
								className={`w-full text-left rounded-xl border px-3 py-2.5 transition cursor-pointer ${
									selected
										? "border-[#00e599] bg-[rgba(0,229,153,0.1)]"
										: "border-[var(--line)] bg-[var(--surface-strong)] hover:border-[#00e599]/50"
								}`}
							>
								<div className="flex items-center justify-between gap-2">
									<span className="inline-flex items-center gap-1.5 font-mono text-xs font-semibold text-[var(--sea-ink)] truncate">
										<FileText className="h-3.5 w-3.5 flex-shrink-0 text-[var(--lagoon-deep)]" />
										<span className="truncate">{file.relPath}</span>
									</span>
									<span className="text-[10px] font-mono text-[var(--sea-ink-soft)] flex-shrink-0">
										{file.sizeBytes}B
									</span>
								</div>
								<div className="mt-1.5">
									<OriginBadge origin={file.origin} label={file.originLabel} />
								</div>
							</button>
						);
					})}
				</div>
			</aside>

			{/* Raw File Editor Pane */}
			<section className="lg:col-span-8 island-shell rounded-2xl p-4 sm:p-5 space-y-4">
				{!activeFile ? (
					<p className="text-sm text-[var(--sea-ink-soft)] m-0">
						No configuration files found under <code>conf/</code>.
					</p>
				) : (
					<>
						<div className="flex flex-wrap items-center justify-between gap-3 pb-3 border-b border-[var(--line)]">
							<div className="flex flex-wrap items-center gap-2 min-w-0">
								<h3 className="font-mono text-sm font-bold text-[var(--sea-ink)] m-0 truncate">
									{activeFile.relPath}
								</h3>
								<OriginBadge
									origin={activeFile.origin}
									label={activeFile.originLabel}
								/>
								{isDirty && (
									<span className="rounded-full bg-amber-500/15 border border-amber-500/35 px-2 py-0.5 text-[11px] font-semibold text-amber-600 dark:text-amber-300">
										Unsaved changes
									</span>
								)}
							</div>
							<span className="text-xs font-mono text-[var(--sea-ink-soft)]">
								{activeFile.sizeBytes} bytes
							</span>
						</div>

						{activeFile.origin === "hosted_app" && (
							<div className="rounded-xl border border-sky-500/30 bg-sky-500/10 p-3.5 text-xs text-sky-800 dark:text-sky-200 space-y-1">
								<div className="font-bold flex items-center gap-1.5">
									<AlertTriangle className="h-4 w-4 flex-shrink-0" />
									Hosted App Managed Route
								</div>
								<p className="m-0">
									Managed by <code>deploy-app</code>; CLI redeploys will overwrite
									manual edits. Keep any <code># Hosted App ownership:</code>{" "}
									header intact so deployment ownership checks keep matching.
								</p>
								{activeFile.ownership && (
									<div className="font-mono text-[11px] pt-1 opacity-90">
										Container: {activeFile.ownership.container_name} · Dir:{" "}
										{activeFile.ownership.remote_dir}
									</div>
								)}
							</div>
						)}

						{activeFile.origin === "factory_core" && (
							<div className="rounded-xl border border-amber-500/35 bg-amber-500/10 p-3.5 text-xs text-amber-800 dark:text-amber-200 space-y-1">
								<div className="font-bold flex items-center gap-1.5">
									<ShieldAlert className="h-4 w-4 flex-shrink-0" />
									Factory Core Configuration
								</div>
								<p className="m-0">
									Editing or deleting Factory Core files can break wildcard TLS or
									lock out <strong>Resources Dashboard</strong>,{" "}
									<strong>Factory Dashboard</strong>, or{" "}
									<strong>Dashboard Deployer</strong>.
								</p>
							</div>
						)}

						{caddyfileMissingImport && (
							<div className="rounded-xl border border-rose-500/35 bg-rose-500/10 p-3 text-xs text-rose-500 font-medium">
								Warning: <code>Caddyfile</code> no longer contains{" "}
								<code>import /etc/caddy/sites/*.caddy</code>. Saving without it
								will disable all site files under <code>conf/sites/</code>.
							</div>
						)}

						{saveError && (
							<div className="rounded-xl border border-rose-500/35 bg-rose-500/10 p-3.5 text-xs text-rose-500 space-y-2">
								<p className="font-bold m-0">{saveError}</p>
								{saveErrorDetail && (
									<pre className="m-0 whitespace-pre-wrap font-mono text-[11px] bg-black/20 rounded-lg p-2.5 overflow-x-auto">
										{saveErrorDetail}
									</pre>
								)}
							</div>
						)}

						<textarea
							aria-label={`Raw editor for ${activeFile.relPath}`}
							value={draft}
							onChange={(e) => setDraft(e.target.value)}
							spellCheck={false}
							rows={18}
							className="w-full rounded-xl border border-[var(--line)] bg-[var(--surface-strong)] p-3.5 font-mono text-xs sm:text-sm text-[var(--sea-ink)] leading-relaxed focus:outline-none focus:border-[#00e599]"
						/>

						{(needsProtectionConfirmation || activeFile.isProtected) && (
							<label className="flex items-start gap-2 rounded-xl border border-[var(--line)] bg-[var(--surface)] p-3 text-xs text-[var(--sea-ink)] cursor-pointer">
								<input
									type="checkbox"
									checked={confirmProtected}
									onChange={(e) => setConfirmProtected(e.target.checked)}
									className="mt-0.5 rounded border-[var(--line)]"
								/>
								<span>
									Confirm modifying or deleting this protected{" "}
									<strong>{activeFile.originLabel}</strong> file.
								</span>
							</label>
						)}

						<div className="flex flex-wrap items-center justify-between gap-3 pt-2">
							<div className="flex items-center gap-2">
								<button
									type="button"
									disabled={!isDirty}
									onClick={() => {
										setDraft(activeFile.content);
										setSaveError(null);
										setSaveErrorDetail(null);
									}}
									className="inline-flex items-center gap-1.5 rounded-xl border border-[var(--line)] px-3 py-2 text-xs font-semibold text-[var(--sea-ink-soft)] hover:text-[var(--sea-ink)] disabled:opacity-45 cursor-pointer"
								>
									<RotateCcw className="h-3.5 w-3.5" />
									Reset
								</button>

								{activeFile.canDelete && (
									<HydratedButton
										disabled={
											mutationsBlocked ||
											deleting ||
											(activeFile.isProtected && !confirmProtected)
										}
										onClick={handleDelete}
										className="inline-flex items-center gap-1.5 rounded-xl border border-rose-500/30 bg-rose-500/10 px-3 py-2 text-xs font-semibold text-rose-500 hover:bg-rose-500/20 disabled:opacity-45"
									>
										{deleting ? (
											<Loader2 className="h-3.5 w-3.5 animate-spin" />
										) : (
											<Trash2 className="h-3.5 w-3.5" />
										)}
										Delete File
									</HydratedButton>
								)}
							</div>

							<HydratedButton
								disabled={
									mutationsBlocked ||
									saving ||
									!isDirty ||
									(needsProtectionConfirmation && !confirmProtected)
								}
								onClick={handleSave}
								className="inline-flex items-center gap-2 rounded-xl bg-[#00e599] px-5 py-2.5 text-xs font-bold text-[#0a1418] shadow-[0_0_14px_rgba(0,229,153,0.28)] hover:bg-[#00c985] disabled:opacity-45"
							>
								{saving ? (
									<Loader2 className="h-3.5 w-3.5 animate-spin" />
								) : (
									<Save className="h-3.5 w-3.5" />
								)}
								{saving
									? "Validating & Reloading..."
									: "Save, Validate & Reload"}
							</HydratedButton>
						</div>
					</>
				)}
			</section>

			{/* Create New Raw File Modal */}
			{isNewModalOpen && (
				<div
					role="dialog"
					aria-modal="true"
					className="fixed inset-0 z-50 flex items-center justify-center bg-black/60 backdrop-blur-sm p-4"
				>
					<div className="island-shell rounded-2xl max-w-lg w-full p-6 border border-[var(--line)] shadow-2xl space-y-4">
						<div className="flex items-center justify-between pb-3 border-b border-[var(--line)]">
							<h3 className="text-base font-bold text-[var(--sea-ink)] m-0">
								Create File Under <code>conf/</code>
							</h3>
							<button
								type="button"
								onClick={() => setIsNewModalOpen(false)}
								className="rounded-lg p-1.5 text-[var(--sea-ink-soft)] hover:text-[var(--sea-ink)] cursor-pointer"
							>
								<X className="h-4 w-4" />
							</button>
						</div>

						{newError && (
							<div className="rounded-xl border border-rose-500/35 bg-rose-500/10 p-3 text-xs text-rose-500 space-y-1.5">
								<p className="font-semibold m-0">{newError}</p>
								{newErrorDetail && (
									<pre className="m-0 whitespace-pre-wrap font-mono text-[11px] bg-black/20 rounded-lg p-2 overflow-x-auto">
										{newErrorDetail}
									</pre>
								)}
							</div>
						)}

						<form onSubmit={handleCreateFile} className="space-y-4">
							<div>
								<label
									htmlFor={newPathId}
									className="block text-xs font-bold uppercase tracking-wider text-[var(--sea-ink-soft)] mb-1.5"
								>
									Relative Path
								</label>
								<input
									id={newPathId}
									type="text"
									required
									value={newRelPath}
									onChange={(e) => setNewRelPath(e.target.value)}
									placeholder="conf/sites/custom.caddy"
									className="w-full rounded-xl border border-[var(--line)] bg-[var(--surface-strong)] px-3.5 py-2 font-mono text-sm text-[var(--sea-ink)] focus:outline-none focus:border-[#00e599]"
								/>
							</div>

							<div>
								<label
									htmlFor={newContentId}
									className="block text-xs font-bold uppercase tracking-wider text-[var(--sea-ink-soft)] mb-1.5"
								>
									File Contents
								</label>
								<textarea
									id={newContentId}
									value={newContent}
									onChange={(e) => setNewContent(e.target.value)}
									rows={8}
									spellCheck={false}
									className="w-full rounded-xl border border-[var(--line)] bg-[var(--surface-strong)] p-3 font-mono text-xs text-[var(--sea-ink)] focus:outline-none focus:border-[#00e599]"
								/>
							</div>

							<div className="flex items-center justify-end gap-2.5">
								<button
									type="button"
									onClick={() => setIsNewModalOpen(false)}
									className="rounded-xl border border-[var(--line)] px-4 py-2 text-xs font-semibold text-[var(--sea-ink-soft)] cursor-pointer"
								>
									Cancel
								</button>
								<button
									type="submit"
									disabled={creating}
									className="inline-flex items-center gap-1.5 rounded-xl bg-[#00e599] px-4 py-2 text-xs font-bold text-[#0a1418] hover:bg-[#00c985] disabled:opacity-50 cursor-pointer"
								>
									{creating && <Loader2 className="h-3.5 w-3.5 animate-spin" />}
									Create, Validate & Reload
								</button>
							</div>
						</form>
					</div>
				</div>
			)}
		</div>
	);
}
