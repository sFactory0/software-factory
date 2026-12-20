"use client";

import { useState } from "react";
import {
	CheckCircle2,
	AlertTriangle,
	RefreshCw,
	ShieldCheck,
	Terminal,
	Network,
	KeyRound,
	Loader2,
} from "lucide-react";
import { HydratedButton } from "@/components/HydratedButton";
import { CLOUDFLARE_DNS_API_TOKEN_ENV } from "@/lib/runtime-constants";
import type {
	CaddyDiagnostics,
	IngressMutationResult,
} from "@/services/ingress/_types";

export interface IngressDiagnosticsPanelProps {
	diagnostics: CaddyDiagnostics;
	validation: { valid: boolean; message: string } | null;
	onValidate: () => Promise<{ valid: boolean; message: string }>;
	onReload: () => Promise<IngressMutationResult>;
	onRefresh: () => Promise<void>;
}

export function IngressDiagnosticsPanel({
	diagnostics,
	validation,
	onValidate,
	onReload,
	onRefresh,
}: IngressDiagnosticsPanelProps) {
	const [busyAction, setBusyAction] = useState<"validate" | "reload" | null>(
		null,
	);
	const [actionFeedback, setActionFeedback] = useState<{
		ok: boolean;
		message: string;
		detail?: string;
	} | null>(null);

	const handleValidate = async () => {
		setBusyAction("validate");
		try {
			const res = await onValidate();
			setActionFeedback({ ok: res.valid, message: res.message });
		} finally {
			setBusyAction(null);
		}
	};

	const handleReload = async () => {
		setBusyAction("reload");
		try {
			const res = await onReload();
			setActionFeedback({
				ok: res.success,
				message: res.message,
				detail: res.errorDetail,
			});
		} finally {
			setBusyAction(null);
		}
	};

	return (
		<div className="space-y-6">
			{/* Action Bar */}
			<div className="island-shell rounded-2xl p-4 sm:p-5 flex flex-col sm:flex-row sm:items-center sm:justify-between gap-4">
				<div className="space-y-1">
					<h3 className="text-sm font-bold text-[var(--sea-ink)] m-0">
						Runtime Actions &amp; Validation
					</h3>
					<p className="text-xs text-[var(--sea-ink-soft)] m-0">
						Container lifecycle (start/stop/compose) stays in the factory CLI; validate or reload configuration here.
					</p>
				</div>
				<div className="flex flex-wrap items-center gap-2.5">
					<HydratedButton
						disabled={!diagnostics.containerRunning || busyAction !== null}
						onClick={handleValidate}
						className="inline-flex items-center gap-1.5 rounded-xl border border-[var(--line)] bg-[var(--surface-strong)] px-3.5 py-2 text-xs font-bold text-[var(--sea-ink)] hover:border-[#00e599]/60 disabled:opacity-45"
					>
						{busyAction === "validate" ? (
							<Loader2 className="h-3.5 w-3.5 animate-spin" />
						) : (
							<ShieldCheck className="h-3.5 w-3.5 text-[#009b67] dark:text-[#00e599]" />
						)}
						Validate Config
					</HydratedButton>

					<HydratedButton
						disabled={
							!diagnostics.containerRunning ||
							diagnostics.pendingRecovery ||
							busyAction !== null
						}
						onClick={handleReload}
						className="inline-flex items-center gap-1.5 rounded-xl bg-[#00e599] px-4 py-2 text-xs font-bold text-[#0a1418] hover:bg-[#00c985] disabled:opacity-45"
					>
						{busyAction === "reload" ? (
							<Loader2 className="h-3.5 w-3.5 animate-spin" />
						) : (
							<RefreshCw className="h-3.5 w-3.5" />
						)}
						Reload Caddy
					</HydratedButton>
				</div>
			</div>

			{actionFeedback && (
				<div
					className={`rounded-2xl border p-4 text-xs space-y-1.5 ${
						actionFeedback.ok
							? "border-emerald-500/35 bg-emerald-500/10 text-emerald-700 dark:text-emerald-300"
							: "border-rose-500/35 bg-rose-500/10 text-rose-500"
					}`}
				>
					<div className="font-bold flex items-center gap-2">
						{actionFeedback.ok ? (
							<CheckCircle2 className="h-4 w-4" />
						) : (
							<AlertTriangle className="h-4 w-4" />
						)}
						{actionFeedback.message}
					</div>
					{actionFeedback.detail && (
						<pre className="m-0 whitespace-pre-wrap font-mono text-[11px] bg-black/20 rounded-lg p-2.5 overflow-x-auto">
							{actionFeedback.detail}
						</pre>
					)}
				</div>
			)}

			{/* Runtime Diagnostics Grid */}
			<div className="grid grid-cols-1 md:grid-cols-2 gap-4">
				<div className="island-shell rounded-2xl p-5 space-y-3">
					<h4 className="text-xs font-bold uppercase tracking-wider text-[var(--sea-ink-soft)] m-0">
						Container &amp; Binary
					</h4>
					<dl className="grid grid-cols-2 gap-y-2 text-xs m-0">
						<dt className="text-[var(--sea-ink-soft)]">Container</dt>
						<dd className="m-0 font-mono font-semibold text-[var(--sea-ink)]">
							{diagnostics.containerName} ({diagnostics.containerStatus})
						</dd>

						<dt className="text-[var(--sea-ink-soft)]">Image</dt>
						<dd className="m-0 font-mono text-[var(--sea-ink)] truncate">
							{diagnostics.image ?? "—"}
						</dd>

						<dt className="text-[var(--sea-ink-soft)]">Caddy Version</dt>
						<dd className="m-0 font-mono text-[var(--sea-ink)]">
							{diagnostics.caddyVersion ?? "—"}
						</dd>

						<dt className="text-[var(--sea-ink-soft)]">Config Validity</dt>
						<dd className="m-0 font-semibold">
							{validation ? (
								<span
									className={
										validation.valid
											? "text-emerald-600 dark:text-emerald-400"
											: "text-rose-500"
									}
								>
									{validation.valid ? "Valid" : "Invalid"}
								</span>
							) : (
								<span className="text-[var(--sea-ink-soft)]">Unavailable</span>
							)}
						</dd>

						<dt className="text-[var(--sea-ink-soft)]">Ports</dt>
						<dd className="m-0 font-mono text-[11px] text-[var(--sea-ink)]">
							{diagnostics.ports.length > 0 ? diagnostics.ports.join(", ") : "—"}
						</dd>
					</dl>
				</div>

				<div className="island-shell rounded-2xl p-5 space-y-3">
					<h4 className="text-xs font-bold uppercase tracking-wider text-[var(--sea-ink-soft)] m-0">
						TLS Modules, Secrets &amp; Networks
					</h4>
					<div className="space-y-3 text-xs">
						<div className="flex items-center justify-between gap-2">
							<span className="text-[var(--sea-ink-soft)]">
								Cloudflare DNS Module (<code>dns.providers.cloudflare</code>)
							</span>
							<span
								className={`rounded-full px-2.5 py-0.5 font-semibold border ${
									diagnostics.hasCloudflareModule
										? "border-emerald-500/35 bg-emerald-500/10 text-emerald-700 dark:text-emerald-300"
										: "border-[var(--line)] bg-[var(--chip-bg)] text-[var(--sea-ink-soft)]"
								}`}
							>
								{diagnostics.hasCloudflareModule
									? `Loaded (${diagnostics.modulesCount} modules)`
									: "Not loaded"}
							</span>
						</div>

						<div className="flex items-center justify-between gap-2">
							<span className="inline-flex items-center gap-1.5 text-[var(--sea-ink-soft)]">
								<KeyRound className="h-3.5 w-3.5" />
								<code>{CLOUDFLARE_DNS_API_TOKEN_ENV}</code> in <code>.env</code>
							</span>
							<span
								data-testid="cf-token-status"
								className={`rounded-full px-2.5 py-0.5 font-semibold border ${
									diagnostics.cloudflareTokenConfigured
										? "border-emerald-500/35 bg-emerald-500/10 text-emerald-700 dark:text-emerald-300"
										: "border-amber-500/35 bg-amber-500/10 text-amber-700 dark:text-amber-300"
								}`}
							>
								{diagnostics.cloudflareTokenConfigured ? "Configured" : "Missing"}
							</span>
						</div>

						<div className="space-y-1.5">
							<div className="inline-flex items-center gap-1.5 text-[var(--sea-ink-soft)]">
								<Network className="h-3.5 w-3.5" />
								Attached Docker Networks
							</div>
							<div className="flex flex-wrap gap-1.5">
								{diagnostics.networks.length > 0 ? (
									diagnostics.networks.map((net) => (
										<span
											key={net}
											className={`rounded-full border px-2.5 py-0.5 font-mono text-[11px] ${
												net === "dbhost-network"
													? "border-[#00e599]/50 bg-[rgba(0,229,153,0.1)] text-[var(--sea-ink)] font-semibold"
													: "border-[var(--line)] bg-[var(--chip-bg)] text-[var(--sea-ink-soft)]"
											}`}
										>
											{net}
										</span>
									))
								) : (
									<span className="text-[var(--sea-ink-soft)]">None attached</span>
								)}
							</div>
						</div>
					</div>
				</div>
			</div>

			{/* Read-Only docker-compose.override.yml */}
			<div className="island-shell rounded-2xl p-5 space-y-3">
				<div className="flex items-center justify-between">
					<h4 className="text-xs font-bold uppercase tracking-wider text-[var(--sea-ink-soft)] m-0">
						Read-Only: <code>docker-compose.override.yml</code>
					</h4>
					<span className="text-[11px] text-[var(--sea-ink-soft)]">
						Managed via CLI / Central Config Store
					</span>
				</div>
				{diagnostics.composeOverride !== null ? (
					<pre className="m-0 rounded-xl border border-[var(--line)] bg-[var(--surface-strong)] p-3.5 font-mono text-xs text-[var(--sea-ink)] overflow-x-auto">
						{diagnostics.composeOverride}
					</pre>
				) : (
					<p className="text-xs text-[var(--sea-ink-soft)] m-0">
						No <code>docker-compose.override.yml</code> present in{" "}
						<code>{diagnostics.caddyDir}</code>.
					</p>
				)}
			</div>

			{/* Recent Logs */}
			<div className="island-shell rounded-2xl p-5 space-y-3">
				<div className="flex items-center justify-between gap-2">
					<h4 className="text-xs font-bold uppercase tracking-wider text-[var(--sea-ink-soft)] m-0 inline-flex items-center gap-1.5">
						<Terminal className="h-3.5 w-3.5" />
						Recent Caddy Logs (last 80 lines)
					</h4>
					<button
						type="button"
						onClick={() => void onRefresh()}
						className="inline-flex items-center gap-1 rounded-lg border border-[var(--line)] px-2.5 py-1 text-[11px] font-semibold text-[var(--sea-ink-soft)] hover:text-[var(--sea-ink)] cursor-pointer"
					>
						<RefreshCw className="h-3 w-3" />
						Refresh Logs
					</button>
				</div>
				{diagnostics.recentLogs.length > 0 ? (
					<pre className="m-0 max-h-80 overflow-y-auto rounded-xl border border-[var(--line)] bg-[#0c161a] p-3.5 font-mono text-[11px] text-emerald-100 leading-relaxed whitespace-pre-wrap">
						{diagnostics.recentLogs.join("\n")}
					</pre>
				) : (
					<p className="text-xs text-[var(--sea-ink-soft)] m-0">
						{diagnostics.containerRunning
							? "No log lines returned."
							: "Container logs unavailable while Caddy is stopped."}
					</p>
				)}
			</div>
		</div>
	);
}
