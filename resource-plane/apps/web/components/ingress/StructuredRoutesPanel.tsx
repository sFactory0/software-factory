"use client";

import { useState, useId } from "react";
import {
	Plus,
	Search,
	Edit3,
	Trash2,
	FileCode2,
	ExternalLink,
	AlertTriangle,
	X,
	Server,
	Loader2,
	ShieldAlert,
} from "lucide-react";
import { HydratedButton } from "@/components/HydratedButton";
import { OriginBadge } from "./OriginBadge";
import type {
	DockerUpstreamCandidate,
	IngressMutationResult,
	IngressOrigin,
	ParsedCaddyRoute,
	RouteKind,
	SaveStructuredRouteInput,
	WildcardSiteSummary,
} from "@/services/ingress/_types";

export interface StructuredRoutesPanelProps {
	routes: ParsedCaddyRoute[];
	wildcardSite: WildcardSiteSummary | null;
	upstreamCandidates: DockerUpstreamCandidate[];
	containerRunning: boolean;
	pendingRecovery: boolean;
	onSaveRoute: (input: SaveStructuredRouteInput) => Promise<IngressMutationResult>;
	onDeleteRoute: (relPath: string) => Promise<IngressMutationResult>;
	onOpenRawFile: (relPath: string) => void;
}

export function StructuredRoutesPanel({
	routes,
	wildcardSite,
	upstreamCandidates,
	containerRunning,
	pendingRecovery,
	onSaveRoute,
	onDeleteRoute,
	onOpenRawFile,
}: StructuredRoutesPanelProps) {
	const [search, setSearch] = useState("");
	const [originFilter, setOriginFilter] = useState<"all" | IngressOrigin>("all");

	// Modal state
	const [isModalOpen, setIsModalOpen] = useState(false);
	const [editingRelPath, setEditingRelPath] = useState<string | null>(null);
	const [routeKind, setRouteKind] = useState<RouteKind>(
		wildcardSite?.present ? "wildcard_app" : "standalone_site",
	);
	const [slug, setSlug] = useState("");
	const [domainsText, setDomainsText] = useState("");
	const [upstream, setUpstream] = useState("");
	const [flushIntervalZero, setFlushIntervalZero] = useState(false);
	const [tlsInternal, setTlsInternal] = useState(false);
	const [submitting, setSubmitting] = useState(false);
	const [modalError, setModalError] = useState<string | null>(null);
	const [modalErrorDetail, setModalErrorDetail] = useState<string | null>(null);

	// Delete confirmation modal
	const [deletingRoute, setDeletingRoute] = useState<ParsedCaddyRoute | null>(
		null,
	);
	const [deletingBusy, setDeletingBusy] = useState(false);
	const [deleteError, setDeleteError] = useState<string | null>(null);

	const slugInputId = useId();
	const domainsInputId = useId();
	const upstreamInputId = useId();

	const mutationsBlocked = pendingRecovery || !containerRunning;
	const blockReason = pendingRecovery
		? "Pending CLI recovery (.factory-ingress-pending) must be resolved first"
		: !containerRunning
			? "Caddy container must be running to validate & reload changes"
			: undefined;

	const openCreateModal = () => {
		setEditingRelPath(null);
		setRouteKind(wildcardSite?.present ? "wildcard_app" : "standalone_site");
		setSlug("");
		setDomainsText("");
		setUpstream("");
		setFlushIntervalZero(false);
		setTlsInternal(false);
		setModalError(null);
		setModalErrorDetail(null);
		setIsModalOpen(true);
	};

	const openEditModal = (route: ParsedCaddyRoute) => {
		setEditingRelPath(route.filePath);
		setRouteKind(route.routeKind);
		const fileBase = route.filePath.split("/").pop()?.replace(/\.caddy$/, "") ?? "";
		setSlug(fileBase);
		setDomainsText(route.domains.join(", "));
		setUpstream(route.upstream);
		setFlushIntervalZero(route.flushIntervalZero);
		setTlsInternal(route.tlsMode === "internal");
		setModalError(null);
		setModalErrorDetail(null);
		setIsModalOpen(true);
	};

	const handleSubmit = async (e: React.FormEvent) => {
		e.preventDefault();
		const domains = domainsText
			.split(/[\s,]+/)
			.map((d) => d.trim())
			.filter(Boolean);
		if (domains.length === 0) {
			setModalError("Enter at least one domain or hostname.");
			return;
		}
		if (!upstream.trim()) {
			setModalError("Upstream target is required.");
			return;
		}

		setSubmitting(true);
		setModalError(null);
		setModalErrorDetail(null);
		try {
			const res = await onSaveRoute({
				existingRelPath: editingRelPath ?? undefined,
				routeKind,
				slug: slug.trim() || undefined,
				domains,
				upstream: upstream.trim(),
				flushIntervalZero,
				tlsInternal: routeKind === "standalone_site" ? tlsInternal : false,
			});
			if (!res.success) {
				setModalError(res.message);
				setModalErrorDetail(res.errorDetail ?? null);
				return;
			}
			setIsModalOpen(false);
		} finally {
			setSubmitting(false);
		}
	};

	const handleConfirmDelete = async () => {
		if (!deletingRoute) return;
		setDeletingBusy(true);
		setDeleteError(null);
		try {
			const res = await onDeleteRoute(deletingRoute.filePath);
			if (!res.success) {
				setDeleteError(
					res.errorDetail ? `${res.message}\n${res.errorDetail}` : res.message,
				);
				return;
			}
			setDeletingRoute(null);
		} finally {
			setDeletingBusy(false);
		}
	};

	const filteredRoutes = routes.filter((r) => {
		if (originFilter !== "all" && r.origin !== originFilter) return false;
		if (!search.trim()) return true;
		const q = search.trim().toLowerCase();
		return (
			r.domains.some((d) => d.toLowerCase().includes(q)) ||
			r.upstream.toLowerCase().includes(q) ||
			r.filePath.toLowerCase().includes(q) ||
			r.originLabel.toLowerCase().includes(q)
		);
	});

	return (
		<div className="space-y-6">
			{/* Wildcard TLS Summary Banner */}
			{wildcardSite?.present && (
				<div className="island-shell rounded-2xl p-4 sm:p-5 flex flex-col sm:flex-row sm:items-center sm:justify-between gap-3">
					<div className="space-y-1">
						<div className="flex flex-wrap items-center gap-2">
							<span className="text-xs font-bold uppercase tracking-wider text-[#009b67] dark:text-[#00e599]">
								Wildcard Ingress Active
							</span>
							{wildcardSite.baseDomain && (
								<code className="text-xs font-mono">
									*.{wildcardSite.baseDomain}
								</code>
							)}
						</div>
						<p className="text-xs text-[var(--sea-ink-soft)] m-0">
							Wildcard App routes in <code>conf/apps/*.caddy</code> share the
							Cloudflare DNS-01 wildcard certificate without issuing extra
							Let&apos;s Encrypt certificates.
						</p>
					</div>
					<button
						type="button"
						onClick={() => onOpenRawFile("conf/sites/apps-wildcard.caddy")}
						className="inline-flex items-center gap-1.5 rounded-xl border border-[var(--line)] bg-[var(--surface-strong)] px-3 py-2 text-xs font-semibold text-[var(--sea-ink)] hover:border-[#00e599]/60 transition flex-shrink-0 cursor-pointer"
					>
						<FileCode2 className="h-3.5 w-3.5" />
						Inspect apps-wildcard.caddy
					</button>
				</div>
			)}

			{/* Filter & Add Toolbar */}
			<div className="flex flex-col lg:flex-row lg:items-center lg:justify-between gap-4">
				<div className="flex flex-col sm:flex-row sm:items-center gap-3 flex-1">
					<div className="relative w-full sm:w-72">
						<Search className="absolute left-3 top-2.5 h-4 w-4 text-[var(--sea-ink-soft)]" />
						<input
							type="text"
							value={search}
							onChange={(e) => setSearch(e.target.value)}
							placeholder="Filter domains, upstreams, files..."
							className="w-full rounded-xl border border-[var(--line)] bg-[var(--surface)] pl-9 pr-4 py-2 text-sm text-[var(--sea-ink)] placeholder-[var(--sea-ink-soft)] focus:outline-none focus:border-[#00e599]"
						/>
					</div>

					<div className="flex flex-wrap items-center gap-1.5">
						{(
							[
								{ id: "all", label: "All" },
								{ id: "custom", label: "Custom" },
								{ id: "hosted_app", label: "Hosted App" },
								{ id: "factory_core", label: "Factory Core" },
							] as const
						).map((opt) => (
							<button
								key={opt.id}
								type="button"
								onClick={() => setOriginFilter(opt.id)}
								className={`rounded-full px-3 py-1 text-xs font-semibold border transition cursor-pointer ${
									originFilter === opt.id
										? "border-[#00e599] bg-[rgba(0,229,153,0.14)] text-[var(--sea-ink)]"
										: "border-[var(--line)] bg-[var(--surface)] text-[var(--sea-ink-soft)] hover:text-[var(--sea-ink)]"
								}`}
							>
								{opt.label}
							</button>
						))}
					</div>
				</div>

				<HydratedButton
					data-testid="add-route-btn"
					disabled={mutationsBlocked}
					title={blockReason}
					onClick={openCreateModal}
					className="inline-flex items-center justify-center gap-2 rounded-xl bg-[#00e599] px-4 py-2.5 text-sm font-bold text-[#0a1418] shadow-[0_0_16px_rgba(0,229,153,0.3)] transition hover:bg-[#00c985] disabled:opacity-50"
				>
					<Plus className="h-4 w-4" />
					Add Custom Route
				</HydratedButton>
			</div>

			{/* Routes List */}
			{filteredRoutes.length === 0 ? (
				<div className="island-shell rounded-2xl p-10 text-center">
					<p className="text-sm text-[var(--sea-ink-soft)] m-0">
						No Caddy routes match the current filter.
					</p>
				</div>
			) : (
				<div className="space-y-3">
					{filteredRoutes.map((route) => (
						<div
							key={route.id}
							data-testid={`route-card-${route.filePath}`}
							className="island-shell rounded-2xl p-4 sm:p-5 flex flex-col lg:flex-row lg:items-center lg:justify-between gap-4"
						>
							<div className="min-w-0 space-y-2">
								<div className="flex flex-wrap items-center gap-2">
									{route.domains.map((domain) => {
										const clickable =
											!domain.startsWith("*.") &&
											!domain.startsWith("@") &&
											domain.includes(".");
										return clickable ? (
											<a
												key={domain}
												href={`https://${domain}`}
												target="_blank"
												rel="noreferrer"
												className="inline-flex items-center gap-1 font-mono text-sm font-bold text-[var(--sea-ink)] hover:text-[#009b67] dark:hover:text-[#00e599] no-underline"
											>
												<span>{domain}</span>
												<ExternalLink className="h-3 w-3 opacity-70" />
											</a>
										) : (
											<span
												key={domain}
												className="font-mono text-sm font-bold text-[var(--sea-ink)]"
											>
												{domain}
											</span>
										);
									})}

									<OriginBadge origin={route.origin} label={route.originLabel} />

									<span className="rounded-full border border-[var(--line)] bg-[var(--chip-bg)] px-2 py-0.5 text-[11px] font-medium text-[var(--sea-ink-soft)]">
										{route.routeKind === "wildcard_app"
											? "Wildcard App Snippet"
											: "Standalone Site"}
									</span>

									{route.tlsMode && (
										<span className="rounded-full border border-[var(--line)] bg-[var(--surface)] px-2 py-0.5 font-mono text-[10px] text-[var(--sea-ink-soft)]">
											tls:{route.tlsMode}
										</span>
									)}
									{route.flushIntervalZero && (
										<span className="rounded-full border border-emerald-500/30 bg-emerald-500/10 px-2 py-0.5 font-mono text-[10px] text-emerald-700 dark:text-emerald-300">
											flush_interval -1
										</span>
									)}
								</div>

								<div className="flex flex-wrap items-center gap-x-4 gap-y-1 text-xs text-[var(--sea-ink-soft)]">
									<span>
										Upstream:{" "}
										<code className="font-mono text-[var(--sea-ink)]">
											{route.upstream}
										</code>
									</span>
									<span>
										File: <code className="font-mono">{route.filePath}</code>
									</span>
									{route.ownership && (
										<span>
											Container:{" "}
											<code className="font-mono">
												{route.ownership.container_name}
											</code>
										</span>
									)}
								</div>
							</div>

							<div className="flex flex-wrap items-center gap-2 flex-shrink-0">
								{route.editableStructured ? (
									<>
										<HydratedButton
											disabled={mutationsBlocked}
											title={blockReason}
											onClick={() => openEditModal(route)}
											className="inline-flex items-center gap-1.5 rounded-xl border border-[var(--line)] bg-[var(--surface-strong)] px-3 py-1.5 text-xs font-semibold text-[var(--sea-ink)] hover:border-[#00e599]/60 disabled:opacity-50"
										>
											<Edit3 className="h-3.5 w-3.5" />
											Edit
										</HydratedButton>
										<button
											type="button"
											onClick={() => onOpenRawFile(route.filePath)}
											className="inline-flex items-center gap-1.5 rounded-xl border border-[var(--line)] bg-[var(--surface)] px-3 py-1.5 text-xs font-semibold text-[var(--sea-ink-soft)] hover:text-[var(--sea-ink)] cursor-pointer"
										>
											<FileCode2 className="h-3.5 w-3.5" />
											Raw
										</button>
										<HydratedButton
											disabled={mutationsBlocked}
											title={blockReason}
											onClick={() => {
												setDeleteError(null);
												setDeletingRoute(route);
											}}
											className="inline-flex items-center gap-1.5 rounded-xl border border-rose-500/30 bg-rose-500/10 px-3 py-1.5 text-xs font-semibold text-rose-500 hover:bg-rose-500/20 disabled:opacity-50"
										>
											<Trash2 className="h-3.5 w-3.5" />
											Delete
										</HydratedButton>
									</>
								) : (
									<button
										type="button"
										title={route.readOnlyReason}
										onClick={() => onOpenRawFile(route.filePath)}
										className="inline-flex items-center gap-1.5 rounded-xl border border-[var(--line)] bg-[var(--surface-strong)] px-3 py-1.5 text-xs font-semibold text-[var(--sea-ink)] hover:border-[#00e599]/60 cursor-pointer"
									>
										<FileCode2 className="h-3.5 w-3.5" />
										Open in Raw Editor
									</button>
								)}
							</div>
						</div>
					))}
				</div>
			)}

			{/* Add / Edit Structured Route Modal */}
			{isModalOpen && (
				<div
					role="dialog"
					aria-modal="true"
					className="fixed inset-0 z-50 flex items-center justify-center bg-black/60 backdrop-blur-sm p-4 overflow-y-auto"
				>
					<div className="island-shell rounded-2xl max-w-lg w-full p-6 border border-[var(--line)] shadow-2xl my-8">
						<div className="flex items-center justify-between pb-4 border-b border-[var(--line)] mb-5">
							<div>
								<h3 className="text-lg font-bold text-[var(--sea-ink)] m-0">
									{editingRelPath
										? `Edit Route (${editingRelPath})`
										: "Add Custom Reverse-Proxy Route"}
								</h3>
								<p className="text-xs text-[var(--sea-ink-soft)] m-0 mt-0.5">
									Validates with Caddyfile before reload and rolls back automatically on error.
								</p>
							</div>
							<button
								type="button"
								onClick={() => setIsModalOpen(false)}
								className="rounded-lg p-1.5 text-[var(--sea-ink-soft)] hover:text-[var(--sea-ink)] hover:bg-[var(--line)] cursor-pointer"
							>
								<X className="h-5 w-5" />
							</button>
						</div>

						{modalError && (
							<div className="mb-4 rounded-xl border border-rose-500/30 bg-rose-500/10 p-3 text-xs text-rose-500 space-y-1.5">
								<p className="font-semibold m-0">{modalError}</p>
								{modalErrorDetail && (
									<pre className="m-0 whitespace-pre-wrap font-mono text-[11px] bg-black/20 rounded-lg p-2 overflow-x-auto">
										{modalErrorDetail}
									</pre>
								)}
							</div>
						)}

						<form onSubmit={handleSubmit} className="space-y-4">
							{!editingRelPath && (
								<div>
									<span className="block text-xs font-bold uppercase tracking-wider text-[var(--sea-ink-soft)] mb-2">
										Route Mode
									</span>
									<div className="grid grid-cols-1 sm:grid-cols-2 gap-2.5">
										<button
											type="button"
											disabled={!wildcardSite?.present}
											onClick={() => setRouteKind("wildcard_app")}
											className={`rounded-xl border p-3 text-left transition ${
												routeKind === "wildcard_app"
													? "border-[#00e599] bg-[rgba(0,229,153,0.1)]"
													: "border-[var(--line)] bg-[var(--surface-strong)]"
											} ${!wildcardSite?.present ? "opacity-45 cursor-not-allowed" : "cursor-pointer"}`}
										>
											<div className="text-xs font-bold text-[var(--sea-ink)]">
												Wildcard App Snippet
											</div>
											<div className="text-[11px] text-[var(--sea-ink-soft)] mt-0.5">
												<code>conf/apps/*.caddy</code> (shared wildcard cert)
											</div>
										</button>

										<button
											type="button"
											onClick={() => setRouteKind("standalone_site")}
											className={`rounded-xl border p-3 text-left transition cursor-pointer ${
												routeKind === "standalone_site"
													? "border-[#00e599] bg-[rgba(0,229,153,0.1)]"
													: "border-[var(--line)] bg-[var(--surface-strong)]"
											}`}
										>
											<div className="text-xs font-bold text-[var(--sea-ink)]">
												Standalone Site Block
											</div>
											<div className="text-[11px] text-[var(--sea-ink-soft)] mt-0.5">
												<code>conf/sites/*.caddy</code> (dedicated domain/TLS)
											</div>
										</button>
									</div>
								</div>
							)}

							{!editingRelPath && (
								<div>
									<label
										htmlFor={slugInputId}
										className="block text-xs font-bold uppercase tracking-wider text-[var(--sea-ink-soft)] mb-1.5"
									>
										Route File Slug
									</label>
									<input
										id={slugInputId}
										type="text"
										value={slug}
										onChange={(e) => setSlug(e.target.value)}
										placeholder="auto-derived from domain (e.g. api-preview)"
										className="w-full rounded-xl border border-[var(--line)] bg-[var(--surface-strong)] px-3.5 py-2 font-mono text-sm text-[var(--sea-ink)] focus:outline-none focus:border-[#00e599]"
									/>
								</div>
							)}

							<div>
								<label
									htmlFor={domainsInputId}
									className="block text-xs font-bold uppercase tracking-wider text-[var(--sea-ink-soft)] mb-1.5"
								>
									Domain(s) / Hostname(s) <span className="text-rose-500">*</span>
								</label>
								<input
									id={domainsInputId}
									type="text"
									required
									value={domainsText}
									onChange={(e) => setDomainsText(e.target.value)}
									placeholder={
										routeKind === "wildcard_app" && wildcardSite?.baseDomain
											? `preview.${wildcardSite.baseDomain}`
											: "api.example.com"
									}
									className="w-full rounded-xl border border-[var(--line)] bg-[var(--surface-strong)] px-3.5 py-2 font-mono text-sm text-[var(--sea-ink)] focus:outline-none focus:border-[#00e599]"
								/>
								<p className="mt-1 text-[11px] text-[var(--sea-ink-soft)] m-0">
									Separate multiple hostnames with commas or spaces.
								</p>
							</div>

							<div>
								<label
									htmlFor={upstreamInputId}
									className="block text-xs font-bold uppercase tracking-wider text-[var(--sea-ink-soft)] mb-1.5"
								>
									Upstream Target <span className="text-rose-500">*</span>
								</label>
								<input
									id={upstreamInputId}
									type="text"
									required
									value={upstream}
									onChange={(e) => setUpstream(e.target.value)}
									placeholder="my-app-web:3000 or host.docker.internal:8080"
									className="w-full rounded-xl border border-[var(--line)] bg-[var(--surface-strong)] px-3.5 py-2 font-mono text-sm text-[var(--sea-ink)] focus:outline-none focus:border-[#00e599]"
								/>

								{upstreamCandidates.length > 0 && (
									<div className="mt-2.5 space-y-1.5">
										<div className="flex items-center gap-1.5 text-[11px] font-semibold text-[var(--sea-ink-soft)]">
											<Server className="h-3 w-3" />
											Running Docker Containers (click to fill)
										</div>
										<div className="flex flex-wrap gap-1.5 max-h-28 overflow-y-auto">
											{upstreamCandidates.flatMap((c) =>
												c.suggestedUpstreams.map((target) => (
													<button
														key={target}
														type="button"
														onClick={() => setUpstream(target)}
														title={`Networks: ${c.networks.join(", ") || "none"}`}
														className={`rounded-lg border px-2 py-1 font-mono text-[11px] transition cursor-pointer ${
															upstream === target
																? "border-[#00e599] bg-[rgba(0,229,153,0.14)] text-[var(--sea-ink)] font-bold"
																: "border-[var(--line)] bg-[var(--surface)] text-[var(--sea-ink-soft)] hover:text-[var(--sea-ink)]"
														}`}
													>
														{target}
													</button>
												)),
											)}
										</div>
									</div>
								)}
							</div>

							<div className="space-y-2 pt-1">
								<label className="flex items-center gap-2 text-xs text-[var(--sea-ink)] cursor-pointer">
									<input
										type="checkbox"
										checked={flushIntervalZero}
										onChange={(e) => setFlushIntervalZero(e.target.checked)}
										className="rounded border-[var(--line)]"
									/>
									<span>
										Disable response buffering (<code>flush_interval -1</code> for SSE / streaming)
									</span>
								</label>

								{routeKind === "standalone_site" && (
									<label className="flex items-center gap-2 text-xs text-[var(--sea-ink)] cursor-pointer">
										<input
											type="checkbox"
											checked={tlsInternal}
											onChange={(e) => setTlsInternal(e.target.checked)}
											className="rounded border-[var(--line)]"
										/>
										<span>
											Use local/self-signed certificate (<code>tls internal</code>)
										</span>
									</label>
								)}
							</div>

							<div className="flex items-center justify-end gap-3 pt-4 border-t border-[var(--line)]">
								<button
									type="button"
									onClick={() => setIsModalOpen(false)}
									className="rounded-xl border border-[var(--line)] px-4 py-2 text-xs font-semibold text-[var(--sea-ink-soft)] hover:text-[var(--sea-ink)] cursor-pointer"
								>
									Cancel
								</button>
								<button
									type="submit"
									disabled={submitting}
									className="inline-flex items-center gap-2 rounded-xl bg-[#00e599] px-5 py-2 text-xs font-bold text-[#0a1418] hover:bg-[#00c985] disabled:opacity-50 cursor-pointer"
								>
									{submitting && <Loader2 className="h-3.5 w-3.5 animate-spin" />}
									{submitting ? "Validating & Reloading..." : "Save & Reload Caddy"}
								</button>
							</div>
						</form>
					</div>
				</div>
			)}

			{/* Delete Custom Route Confirm Modal */}
			{deletingRoute && (
				<div
					role="dialog"
					aria-modal="true"
					className="fixed inset-0 z-50 flex items-center justify-center bg-black/60 backdrop-blur-sm p-4"
				>
					<div className="island-shell rounded-2xl max-w-md w-full p-6 border border-[var(--line)] shadow-2xl space-y-4">
						<div className="flex items-start gap-3">
							<div className="h-10 w-10 rounded-xl bg-rose-500/10 border border-rose-500/30 flex items-center justify-center text-rose-500 flex-shrink-0">
								<ShieldAlert className="h-5 w-5" />
							</div>
							<div>
								<h3 className="text-base font-bold text-[var(--sea-ink)] m-0">
									Delete Custom Route?
								</h3>
								<p className="text-xs text-[var(--sea-ink-soft)] m-0 mt-1">
									Removes <code>{deletingRoute.filePath}</code> (
									{deletingRoute.domains.join(", ")}) and reloads Caddy.
								</p>
							</div>
						</div>

						{deleteError && (
							<div className="rounded-xl border border-rose-500/30 bg-rose-500/10 p-3 text-xs text-rose-500 whitespace-pre-wrap">
								{deleteError}
							</div>
						)}

						<div className="flex items-center justify-end gap-2.5 pt-2">
							<button
								type="button"
								onClick={() => setDeletingRoute(null)}
								className="rounded-xl border border-[var(--line)] px-4 py-2 text-xs font-semibold text-[var(--sea-ink-soft)] hover:text-[var(--sea-ink)] cursor-pointer"
							>
								Cancel
							</button>
							<button
								type="button"
								disabled={deletingBusy}
								onClick={handleConfirmDelete}
								className="inline-flex items-center gap-1.5 rounded-xl bg-rose-600 px-4 py-2 text-xs font-bold text-white hover:bg-rose-700 disabled:opacity-50 cursor-pointer"
							>
								{deletingBusy ? (
									<Loader2 className="h-3.5 w-3.5 animate-spin" />
								) : (
									<AlertTriangle className="h-3.5 w-3.5" />
								)}
								Delete & Reload
							</button>
						</div>
					</div>
				</div>
			)}
		</div>
	);
}
