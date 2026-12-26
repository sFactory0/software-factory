"use client";

import Link from "next/link";
import { usePathname } from "next/navigation";
import { useEffect, useState } from "react";
import type { ServicesHealth } from "../types/health";
import type { IngressSummary } from "../services/ingress/_types";
import {
	DEFAULT_POSTGRES_PORT,
	SEAWEEDFS_S3_PORT,
} from "../lib/runtime-constants";
import ThemeToggle from "./ThemeToggle";

export interface HeaderProps {
	initialHealth?: ServicesHealth | null;
	initialIngressSummary?: IngressSummary | null;
}

export default function Header({
	initialHealth = null,
	initialIngressSummary = null,
}: HeaderProps) {
	const pathname = usePathname();
	const [health, setHealth] = useState<ServicesHealth | null>(initialHealth);
	const [ingress, setIngress] = useState<IngressSummary | null>(
		initialIngressSummary,
	);

	useEffect(() => {
		let active = true;

		const fetchStatus = async () => {
			try {
				const [healthRes, ingressRes] = await Promise.all([
					fetch("/api/health", { cache: "no-store" }),
					fetch("/api/ingress/summary", { cache: "no-store" }),
				]);
				if (active && healthRes.ok) {
					setHealth((await healthRes.json()) as ServicesHealth);
				}
				if (active && ingressRes.ok) {
					setIngress((await ingressRes.json()) as IngressSummary);
				}
			} catch {
				// Keep prior state on transient network error
			}
		};

		fetchStatus();
		const interval = setInterval(fetchStatus, 10000);
		return () => {
			active = false;
			clearInterval(interval);
		};
	}, []);

	const pgStatus = health?.postgres.status ?? "stopped";
	const swStatus = health?.seaweedfs.status ?? "stopped";
	const caddyDetected = ingress?.detected ?? false;
	const caddyRunning = ingress?.containerRunning ?? false;
	const isIngressActive = pathname?.startsWith("/ingress") ?? false;
	const isProjectsActive = !isIngressActive;

	return (
		<header className="sticky top-0 z-50 border-b border-[var(--line)] bg-[var(--header-bg)] px-4 backdrop-blur-lg">
			<nav className="page-wrap flex flex-wrap items-center gap-x-3 gap-y-2 py-3 sm:py-3.5">
				<h2 className="m-0 flex-shrink-0 text-base font-semibold tracking-tight">
					<Link
						href="/"
						className="inline-flex items-center gap-2 rounded-full border border-[var(--chip-line)] bg-[var(--chip-bg)] px-3 py-1.5 text-sm text-[var(--sea-ink)] no-underline shadow-[0_8px_24px_rgba(30,90,72,0.08)] sm:px-4 sm:py-2"
					>
						<span className="h-2.5 w-2.5 rounded-full bg-[#00e599] shadow-[0_0_8px_#00e599]" />
						Resources Dashboard
					</Link>
				</h2>

				{/* Live Service Health Pills */}
				<div
					data-testid="service-health-pills"
					className="flex flex-wrap items-center gap-2"
				>
					{/* PostgreSQL Health Pill */}
					<div
						data-testid="postgres-health-pill"
						className="inline-flex items-center gap-1.5 rounded-full border border-[var(--chip-line)] bg-[var(--chip-bg)] px-2.5 py-1 text-xs font-medium text-[var(--sea-ink)] shadow-xs"
						title={`PostgreSQL: ${pgStatus} (Port: ${health?.postgres.port ?? DEFAULT_POSTGRES_PORT})`}
					>
						<span
							className={`h-2 w-2 rounded-full ${
								pgStatus === "healthy"
									? "bg-emerald-500 shadow-[0_0_6px_rgba(16,185,129,0.7)]"
									: pgStatus === "starting"
										? "bg-amber-400 animate-pulse"
										: "bg-rose-500"
							}`}
						/>
						<span className="font-semibold">Postgres</span>
						<span className="font-mono text-[11px] text-[var(--sea-ink-soft)]">
							{pgStatus === "healthy"
								? `:${health?.postgres.port ?? DEFAULT_POSTGRES_PORT}`
								: pgStatus}
						</span>
					</div>

					{/* SeaweedFS Health Pill */}
					<div
						data-testid="seaweedfs-health-pill"
						className="inline-flex items-center gap-1.5 rounded-full border border-[var(--chip-line)] bg-[var(--chip-bg)] px-2.5 py-1 text-xs font-medium text-[var(--sea-ink)] shadow-xs"
						title={`SeaweedFS S3: ${swStatus} (Port: ${health?.seaweedfs.port ?? SEAWEEDFS_S3_PORT})`}
					>
						<span
							className={`h-2 w-2 rounded-full ${
								swStatus === "healthy"
									? "bg-emerald-500 shadow-[0_0_6px_rgba(16,185,129,0.7)]"
									: swStatus === "starting"
										? "bg-amber-400 animate-pulse"
										: "bg-rose-500"
							}`}
						/>
						<span className="font-semibold">SeaweedFS</span>
						<span className="font-mono text-[11px] text-[var(--sea-ink-soft)]">
							{swStatus === "healthy" ? `:${health?.seaweedfs.port ?? SEAWEEDFS_S3_PORT}` : swStatus}
						</span>
					</div>

					{/* Host Ingress Proxy (Caddy) Pill */}
					<Link
						href="/ingress"
						data-testid="caddy-health-pill"
						className="inline-flex items-center gap-1.5 rounded-full border border-[var(--chip-line)] bg-[var(--chip-bg)] px-2.5 py-1 text-xs font-medium text-[var(--sea-ink)] no-underline shadow-xs hover:border-[#00e599]/60"
						title={
							caddyDetected
								? `Host Ingress Proxy (Caddy): ${caddyRunning ? "running" : "stopped"} (${ingress?.routeCount ?? 0} routes)`
								: "Host Ingress Proxy (Caddy): not detected"
						}
					>
						<span
							className={`h-2 w-2 rounded-full ${
								!caddyDetected
									? "bg-slate-400"
									: caddyRunning
										? "bg-emerald-500 shadow-[0_0_6px_rgba(16,185,129,0.7)]"
										: "bg-rose-500"
							}`}
						/>
						<span className="font-semibold">Caddy</span>
						<span className="font-mono text-[11px] text-[var(--sea-ink-soft)]">
							{!caddyDetected
								? "not detected"
								: caddyRunning
									? `${ingress?.routeCount ?? 0} routes`
									: "stopped"}
						</span>
					</Link>
				</div>

				<div className="order-3 flex w-full flex-wrap items-center gap-x-5 gap-y-1 pb-1 text-sm font-semibold sm:order-none sm:w-auto sm:flex-nowrap sm:pb-0 sm:ml-2">
					<Link
						href="/"
						className={`nav-link ${isProjectsActive ? "is-active" : ""}`}
					>
						Projects
					</Link>
					<Link
						href="/ingress"
						className={`nav-link ${isIngressActive ? "is-active" : ""}`}
					>
						Host Ingress Proxy (Caddy)
					</Link>
				</div>

				<div className="ml-auto flex items-center gap-1.5 sm:gap-2">
					<ThemeToggle />
				</div>
			</nav>
		</header>
	);
}
