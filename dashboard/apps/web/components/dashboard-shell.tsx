"use client";

import { useEffect, useRef, useState, useSyncExternalStore, type ReactNode } from "react";
import Link from "next/link";
import { usePathname } from "next/navigation";
import {
  ArrowUpRight,
  Gauge,
  BookOpen,
  Check,
  CheckSquare,
  ChevronDown,
  Database,
  Image as ImageIcon,
  FlaskConical,
  Inbox,
  Layers,
  Menu,
  PanelLeftClose,
  PanelLeftOpen,
  PenLine,
  Plus,
  Rocket,
  Search,
  Server,
  Settings,
  TrendingUp,
  X,
  Zap,
  Workflow,
} from "lucide-react";
import { ModalProfileScope } from "@/components/provider-tabs";
import { useInstanceRole } from "@/components/instance-role";
import { InstallAppButton } from "@/components/pwa/install-app-button";
import { QuotaIndicator } from "@/components/quota-indicator";
import { SearchQueryProvider, useSearchQuery } from "@/components/search-query";
import { useDecisions, useInventory, useModalProfile, useScratchpadNotes } from "@/hooks/use-dashboard";
import { useDialogs } from "@/hooks/use-dialogs";
import { useFactoryVersions } from "@/hooks/use-factory-versions";
import { windowBrowser } from "@/lib/dashboard/browser";
import type { FactoryExternalLink } from "@/lib/factory-links";

const EXTERNAL_LINK_ICONS = {
  resources: Database,
  deployer: Rocket,
  docs: BookOpen,
} as const;

/**
 * Per-viewer preference: whether the desktop section sidebar shows labels from lg up. Expanded unless the
 * viewer chose the icon rail. A choice made in this page view wins even when storage is blocked.
 */
const NAV_EXPANDED_STORAGE_KEY = "factory-dashboard-nav-expanded";
let navExpandedChoice: boolean | null = null;
const navExpandedListeners = new Set<() => void>();

function subscribeNavExpanded(listener: () => void) {
  navExpandedListeners.add(listener);
  return () => {
    navExpandedListeners.delete(listener);
  };
}

function readNavExpanded(): boolean {
  if (navExpandedChoice !== null) return navExpandedChoice;
  return windowBrowser.storage.get(NAV_EXPANDED_STORAGE_KEY) !== "false";
}

function writeNavExpanded(expanded: boolean) {
  navExpandedChoice = expanded;
  windowBrowser.storage.set(NAV_EXPANDED_STORAGE_KEY, String(expanded));
  navExpandedListeners.forEach((listener) => listener());
}

interface DashboardShellProps {
  children: ReactNode;
  externalLinks?: FactoryExternalLink[];
}

export function DashboardShell(props: DashboardShellProps) {
  return (
    <SearchQueryProvider>
      <ShellFrame {...props} />
    </SearchQueryProvider>
  );
}

function ShellFrame({ children, externalLinks = [] }: DashboardShellProps) {
  const pathname = usePathname();
  const isAutomationRoute = pathname.startsWith("/automations");
  const instanceRole = useInstanceRole();
  const isStaging = instanceRole === "staging";
  const visibleExternalLinks = isStaging
    ? externalLinks.filter((item) => item.id !== "deployer")
    : externalLinks;
  const { searchQuery, setSearchQuery } = useSearchQuery();
  const { catalog: scratchpadCatalog } = useScratchpadNotes();
  const { version, dashboardCommit } = useFactoryVersions();
  const { openFreshLaunch } = useDialogs();
  const { autoRefresh, setAutoRefresh, apps, sandboxes, snapshots } = useInventory();
  const { decisions } = useDecisions();
  const { selected: selectedProfile, select: selectProfile, profiles } = useModalProfile();

  const [profileMenuOpen, setProfileMenuOpen] = useState(false);
  const [servicesMenuOpen, setServicesMenuOpen] = useState(false);
  const profileMenuRef = useRef<HTMLDivElement | null>(null);
  const servicesMenuRef = useRef<HTMLDivElement | null>(null);
  // The mobile section drawer remembers the route it opened on, so following a link or using Back closes it.
  const [navOpenedPath, setNavOpenedPath] = useState<string | null>(null);
  const navOpen = navOpenedPath === pathname;
  // Desktop only: labels shown on large screens; the rail (icons only) is used otherwise.
  const navExpanded = useSyncExternalStore(subscribeNavExpanded, readNavExpanded, () => true);
  const headerRef = useRef<HTMLElement | null>(null);

  useEffect(() => {
    function handleOutsidePointer(evt: PointerEvent) {
      const target = evt.target as Node;
      if (profileMenuRef.current && !profileMenuRef.current.contains(target)) {
        setProfileMenuOpen(false);
      }
      if (servicesMenuRef.current && !servicesMenuRef.current.contains(target)) {
        setServicesMenuOpen(false);
      }
    }
    function handleKeyDown(evt: KeyboardEvent) {
      if (evt.key === "Escape") {
        setProfileMenuOpen(false);
        setServicesMenuOpen(false);
        setNavOpenedPath(null);
      }
    }
    document.addEventListener("pointerdown", handleOutsidePointer);
    document.addEventListener("keydown", handleKeyDown);
    return () => {
      document.removeEventListener("pointerdown", handleOutsidePointer);
      document.removeEventListener("keydown", handleKeyDown);
    };
  }, []);

  useEffect(() => {
    const header = headerRef.current;
    if (!header) return;
    // The sticky sidebars pin just below the header, whose height changes with the viewport width.
    const publishHeaderOffset = () => {
      const top = parseFloat(getComputedStyle(header).top) || 0;
      document.documentElement.style.setProperty("--shell-header-h", `${top + header.offsetHeight}px`);
    };
    publishHeaderOffset();
    if (typeof ResizeObserver === "undefined") return;
    const observer = new ResizeObserver(publishHeaderOffset);
    observer.observe(header);
    return () => observer.disconnect();
  }, []);

  const hasBackendCommit = Boolean(version?.commit_short && version.commit_short !== "unknown");
  const hasDashboardCommit = Boolean(dashboardCommit && dashboardCommit !== "unknown");
  const showServicesDrawer = visibleExternalLinks.length > 0 || hasBackendCommit || hasDashboardCommit;

  const runningCount = sandboxes.filter((s) => s.running).length;
  const scratchpadCount =
    scratchpadCatalog.raw?.length ?? 0;
  const pendingDecisionCount = decisions.filter((item) => item.state === "pending").length;

  const navItems = [
    { href: "/quotas", label: "Quotas", count: null, Icon: Gauge, id: "nav-tab-quotas" },
    { href: "/usage", label: "Usage", count: null, Icon: TrendingUp, id: "nav-tab-usage" },
    { href: "/automations", label: "Automations", count: null, Icon: Workflow, id: "nav-tab-automations" },
    { href: "/testing", label: "Testing", count: null, Icon: FlaskConical, id: "nav-tab-testing" },
    { href: "/projects", label: "Projects", count: null, Icon: Layers, id: "nav-tab-projects" },
    { href: "/decisions", label: "Decisions", count: pendingDecisionCount, Icon: CheckSquare, id: "nav-tab-decisions" },
    { href: "/agent-feedback", label: "Agent Feedback", count: null, Icon: Inbox, id: "nav-tab-agent-feedback" },
    { href: "/", label: "Builder", count: apps.length, Icon: Zap, id: "nav-tab-builder" },
    {
      href: "/sandboxes",
      label: "Sandboxes",
      count: runningCount,
      Icon: Server,
      id: "nav-tab-sandboxes",
    },
    {
      href: "/snapshots",
      label: "Snapshots",
      count: snapshots.length,
      Icon: ImageIcon,
      id: "nav-tab-snapshots",
    },
    {
      href: "/scratchpad",
      label: "Scratchpad",
      count: scratchpadCount,
      Icon: PenLine,
      id: "nav-tab-scratchpad",
    },
    { href: "/settings", label: "Settings", count: null, Icon: Settings, id: "nav-tab-settings" },
  ];

  const showToolbar = !isAutomationRoute && (!pathname.startsWith("/settings") || pathname.startsWith("/sandboxes"));
  const navClassName = [
    // Below md the sections are a slide-over drawer, shown only when opened from the header.
    "fixed top-[env(safe-area-inset-top)] bottom-0 left-0 z-50 w-[min(18rem,85vw)] flex flex-col gap-1 overflow-y-auto overscroll-contain bg-surface-soft border-r border-hairline p-3 shadow-xl transition-[transform,visibility] duration-200",
    navOpen ? "translate-x-0 visible" : "-translate-x-full invisible",
    // From md up the sections are a sticky sidebar beneath the header: an icon rail, widened on large screens when expanded.
    "md:inset-auto md:top-[var(--shell-header-h,4.5rem)] md:sticky md:z-10 md:h-[calc(100vh_-_var(--shell-header-h,4.5rem))] md:w-14 md:shrink-0 md:translate-x-0 md:visible md:rounded-2xl md:border md:p-2 md:shadow-sm",
    navExpanded ? "lg:w-56" : "",
  ].join(" ");
  const railJustify = navExpanded ? "md:justify-center lg:justify-between" : "md:justify-center";

  const toggleNavExpanded = () => writeNavExpanded(!navExpanded);

  return (
    <div className="min-h-screen flex flex-col bg-canvas text-ink overflow-x-clip">
      <header ref={headerRef} data-dashboard-header className="border-b border-hairline bg-surface-soft/95 backdrop-blur sticky top-0 z-30">
        <div className="max-w-7xl mx-auto px-3 sm:px-6 lg:px-8 py-2 sm:py-2.5 flex flex-col gap-2 xl:flex-row xl:items-center xl:justify-between xl:gap-3">
          <div className="flex items-center justify-between gap-2 min-w-0">
            <div className="flex items-center gap-2.5 sm:gap-3 min-w-0">
              <button
                type="button"
                onClick={() => setNavOpenedPath(navOpen ? null : pathname)}
                aria-label={navOpen ? "Close navigation" : "Open navigation"}
                aria-expanded={navOpen}
                aria-controls="dashboard-nav"
                className="md:hidden inline-flex h-8 w-8 sm:h-9 sm:w-9 flex-shrink-0 items-center justify-center rounded-lg bg-canvas hover:bg-surface-card border border-hairline text-ink transition-colors"
              >
                <Menu className="w-4 h-4" />
              </button>
              <Link
                href="/"
                className="h-8 w-8 sm:h-9 sm:w-9 rounded-lg bg-primary flex-shrink-0 flex items-center justify-center font-bold text-on-primary shadow-sm"
              >
                <Layers className="w-4 h-4 sm:w-5 sm:h-5" />
              </Link>
              <div className="min-w-0">
                <h1 className="text-sm sm:text-lg font-semibold tracking-tight text-ink flex flex-wrap items-center gap-1.5 sm:gap-2 leading-tight">
                  <span className="truncate">Factory Dashboard</span>
                  {isStaging && (
                    <span
                      title="Staging Factory: isolated control plane for pre-production testing"
                      className="inline-flex text-[11px] px-2 py-0.5 rounded-full bg-warning/20 text-warning font-semibold uppercase tracking-wide"
                    >
                      Staging
                    </span>
                  )}
                  <span className="hidden lg:inline-flex text-xs px-2 py-0.5 rounded-full bg-primary/15 text-primary-active font-mono">
                    Factory Backend
                  </span>
                  {hasBackendCommit && version && (
                    <span
                      title={`Factory Backend Ref: ${version.ref} | Commit: ${version.commit}`}
                      className="hidden md:inline-flex text-[11px] px-2 py-0.5 rounded-full bg-surface-card text-muted font-mono border border-hairline"
                    >
                      Backend {version.commit_short}
                      {version.dirty ? "*" : ""}
                    </span>
                  )}
                  {hasDashboardCommit && dashboardCommit && (
                    <span
                      title={`Dashboard Commit: ${dashboardCommit}`}
                      className="hidden md:inline-flex text-[11px] px-2 py-0.5 rounded-full bg-surface-card text-muted font-mono border border-hairline"
                    >
                      UI {dashboardCommit.slice(0, 7)}
                    </span>
                  )}
                </h1>
              </div>
            </div>

            <div className="flex items-center gap-1.5 md:hidden flex-shrink-0">
              <QuotaIndicator />
              {!isAutomationRoute && (
              <button
                type="button"
                onClick={() => setAutoRefresh(!autoRefresh)}
                aria-pressed={autoRefresh}
                aria-label="Toggle 5 second auto-refresh"
                className={`inline-flex items-center gap-1.5 px-2.5 py-1.5 rounded-lg border text-xs font-medium transition-colors ${
                  autoRefresh
                    ? "bg-success/15 border-success/40 text-ink"
                    : "bg-canvas border-hairline text-muted"
                }`}
              >
                <span
                  className={`w-1.5 h-1.5 rounded-full ${
                    autoRefresh ? "bg-success animate-pulse" : "bg-muted-soft"
                  }`}
                />
                <span>5s</span>
              </button>
              )}
            </div>
          </div>

          <div className="flex items-center gap-2 w-full md:w-auto md:justify-end min-w-0">
            <div className="hidden md:flex items-center">
              <QuotaIndicator />
            </div>

            {visibleExternalLinks.length > 0 && (
              <nav aria-label="Factory services" className="hidden lg:flex items-center gap-1.5">
                {visibleExternalLinks.map((item) => {
                  const Icon = EXTERNAL_LINK_ICONS[item.id];
                  return (
                    <a
                      key={item.id}
                      href={item.href}
                      target="_blank"
                      rel="noopener noreferrer"
                      title={item.title}
                      aria-label={item.title}
                      className="inline-flex items-center gap-1 px-2 py-1.5 rounded-lg bg-canvas hover:bg-surface-card border border-hairline text-xs font-medium text-muted hover:text-ink transition-colors whitespace-nowrap"
                    >
                      <Icon className="w-3.5 h-3.5 text-primary flex-shrink-0" />
                      <span>{item.label}</span>
                      <ArrowUpRight className="w-3 h-3 text-muted-soft flex-shrink-0" />
                    </a>
                  );
                })}
              </nav>
            )}

            {!isAutomationRoute && <ModalProfileScope><div ref={profileMenuRef} className="relative flex-1 md:flex-initial min-w-0">
              <button
                type="button"
                aria-haspopup="menu"
                aria-expanded={profileMenuOpen}
                aria-label={`Modal Profile: ${selectedProfile === "all" ? "All Profiles" : selectedProfile}`}
                onClick={() => {
                  setServicesMenuOpen(false);
                  setProfileMenuOpen((v) => !v);
                }}
                className="flex items-center justify-between gap-2 w-full md:w-auto bg-canvas hover:bg-surface-card border border-hairline px-2.5 sm:px-3 py-1.5 rounded-lg text-xs sm:text-sm font-medium text-ink transition-colors shadow-2xs min-w-0"
              >
                <span className="flex items-center gap-1.5 min-w-0">
                  <span className="w-2 h-2 rounded-full bg-success flex-shrink-0" />
                  <span className="text-muted flex-shrink-0">Modal Profile:</span>
                  <span className="font-mono text-primary-active truncate">
                    {selectedProfile === "all" ? "All Profiles" : selectedProfile}
                  </span>
                </span>
                <ChevronDown
                  className={`w-4 h-4 text-muted flex-shrink-0 transition-transform ${
                    profileMenuOpen ? "rotate-180" : ""
                  }`}
                />
              </button>

              {profileMenuOpen && (
                <div
                  role="menu"
                  aria-label="Modal Profiles"
                  className="absolute left-0 md:left-auto md:right-0 mt-2 w-[min(18rem,calc(100vw-1.5rem))] md:w-64 rounded-xl bg-canvas border border-hairline shadow-xl py-1 z-40"
                >
                  <div className="px-4 py-1.5 text-[11px] font-semibold uppercase tracking-wider text-muted">
                    Modal Profile
                  </div>
                  <button
                    type="button"
                    role="menuitemradio"
                    aria-checked={selectedProfile === "all"}
                    onClick={() => {
                      selectProfile("all");
                      setProfileMenuOpen(false);
                    }}
                    className={`w-full text-left px-4 py-2 text-sm hover:bg-surface-soft flex items-center justify-between ${
                      selectedProfile === "all"
                        ? "text-primary-active font-semibold"
                        : "text-body"
                    }`}
                  >
                    <span>All Profiles</span>
                    {selectedProfile === "all" && <Check className="w-4 h-4 text-primary" />}
                  </button>
                  <div className="border-t border-hairline my-1" />
                  {profiles.map((p) => (
                    <button
                      key={p.name}
                      type="button"
                      role="menuitemradio"
                      aria-checked={selectedProfile === p.name}
                      onClick={() => {
                        selectProfile(p.name);
                        setProfileMenuOpen(false);
                      }}
                      className={`w-full text-left px-4 py-2 text-sm hover:bg-surface-soft flex items-center justify-between gap-2 ${
                        selectedProfile === p.name
                          ? "text-primary-active font-semibold"
                          : "text-body"
                      }`}
                    >
                      <span className="font-mono flex items-center gap-1.5 min-w-0">
                        <span className="truncate">{p.name}</span>
                        {p.active && (
                          <span className="text-[10px] px-1.5 py-0.5 rounded bg-success/15 text-success font-mono flex-shrink-0">
                            active
                          </span>
                        )}
                      </span>
                      {selectedProfile === p.name && (
                        <Check className="w-4 h-4 text-primary flex-shrink-0" />
                      )}
                    </button>
                  ))}
                  {profiles.length === 0 && (
                    <div className="px-4 py-2 text-xs text-muted italic">
                      No Modal Profiles configured
                    </div>
                  )}
                </div>
              )}
            </div></ModalProfileScope>}

            <InstallAppButton />

            {showServicesDrawer && (
              <div ref={servicesMenuRef} className="relative lg:hidden flex-shrink-0">
                <button
                  type="button"
                  aria-haspopup="menu"
                  aria-expanded={servicesMenuOpen}
                  onClick={() => {
                    setProfileMenuOpen(false);
                    setServicesMenuOpen((v) => !v);
                  }}
                  className="inline-flex items-center gap-1.5 px-2.5 py-1.5 rounded-lg bg-canvas hover:bg-surface-card border border-hairline text-xs sm:text-sm font-medium text-ink transition-colors"
                >
                  <span>Services</span>
                  <ChevronDown
                    className={`w-3.5 h-3.5 text-muted transition-transform ${
                      servicesMenuOpen ? "rotate-180" : ""
                    }`}
                  />
                </button>

                {servicesMenuOpen && (
                  <div
                    role="menu"
                    aria-label="Factory services and build versions"
                    className="absolute right-0 mt-2 w-60 max-w-[calc(100vw-1.5rem)] rounded-xl bg-canvas border border-hairline shadow-xl py-1.5 z-40"
                  >
                    {visibleExternalLinks.length > 0 && (
                      <>
                        <div className="px-4 py-1 text-[11px] font-semibold uppercase tracking-wider text-muted">
                          Factory Services
                        </div>
                        {visibleExternalLinks.map((item) => {
                          const Icon = EXTERNAL_LINK_ICONS[item.id];
                          return (
                            <a
                              key={item.id}
                              href={item.href}
                              target="_blank"
                              rel="noopener noreferrer"
                              role="menuitem"
                              onClick={() => setServicesMenuOpen(false)}
                              className="px-4 py-2 text-sm text-body hover:bg-surface-soft hover:text-ink flex items-center justify-between gap-2"
                            >
                              <span className="flex items-center gap-2 min-w-0">
                                <Icon className="w-4 h-4 text-primary flex-shrink-0" />
                                <span className="truncate">{item.label}</span>
                              </span>
                              <ArrowUpRight className="w-3.5 h-3.5 text-muted-soft flex-shrink-0" />
                            </a>
                          );
                        })}
                      </>
                    )}
                    {(hasBackendCommit || hasDashboardCommit) && (
                      <div className={`px-4 py-2 space-y-1 text-[11px] font-mono text-muted md:hidden ${visibleExternalLinks.length > 0 ? "border-t border-hairline mt-1 pt-2" : ""}`}>
                        {hasBackendCommit && version && (
                          <div>Backend {version.commit_short}{version.dirty ? "*" : ""}</div>
                        )}
                        {hasDashboardCommit && dashboardCommit && (
                          <div>UI {dashboardCommit.slice(0, 7)}</div>
                        )}
                      </div>
                    )}
                  </div>
                )}
              </div>
            )}

            {!isAutomationRoute && <label className="hidden md:flex items-center gap-2 text-xs text-muted cursor-pointer select-none whitespace-nowrap flex-shrink-0">
              <input
                type="checkbox"
                checked={autoRefresh}
                onChange={(e) => setAutoRefresh(e.target.checked)}
                className="rounded border-hairline text-primary focus:ring-0"
              />
              <span>Auto-refresh (5s)</span>
            </label>}
          </div>
        </div>
      </header>

      {isStaging && (
        <div
          role="status"
          aria-label="Staging Factory notice"
          className="border-b border-warning/30 bg-warning/10 text-ink"
        >
          <div className="max-w-7xl mx-auto px-3 sm:px-6 lg:px-8 py-2 text-xs sm:text-sm">
            <span className="font-semibold text-warning">Staging Factory.</span>{" "}
            Changes here never touch the Live Factory. Host-wide background workers (Quota
            Refresher, Drive Backup, T3 Connect), the Factory Host T3 server, and the Deployment
            Dashboard are disabled in staging.
          </div>
        </div>
      )}

      <div className="flex-1 w-full max-w-7xl mx-auto px-3 sm:px-6 lg:px-8 py-4 sm:py-8 flex items-start gap-4 lg:gap-6">
        {navOpen && (
          <button
            type="button"
            aria-label="Close navigation"
            onClick={() => setNavOpenedPath(null)}
            className="fixed inset-0 z-40 bg-ink/40 md:hidden"
          />
        )}

        <nav id="dashboard-nav" aria-label="Dashboard sections" className={navClassName}>
          <div className={`flex items-center justify-between gap-2 mb-1 ${railJustify}`}>
            <span
              className={`px-2.5 text-[11px] font-semibold uppercase tracking-wider text-muted ${
                navExpanded ? "md:sr-only lg:not-sr-only" : "md:sr-only"
              }`}
            >
              Sections
            </span>
            <button
              type="button"
              onClick={() => setNavOpenedPath(null)}
              aria-label="Close navigation"
              className="md:hidden inline-flex h-8 w-8 items-center justify-center rounded-lg text-muted hover:text-ink hover:bg-surface-card/60"
            >
              <X className="w-4 h-4" />
            </button>
            <button
              type="button"
              onClick={toggleNavExpanded}
              aria-label={navExpanded ? "Collapse sidebar to icons" : "Show sidebar labels"}
              title={navExpanded ? "Collapse sidebar to icons" : "Show sidebar labels"}
              className="hidden lg:inline-flex h-8 w-8 items-center justify-center rounded-lg text-muted hover:text-ink hover:bg-surface-card/60"
            >
              {navExpanded ? <PanelLeftClose className="w-4 h-4" /> : <PanelLeftOpen className="w-4 h-4" />}
            </button>
          </div>

          <div className="flex flex-col gap-0.5">
            {navItems.map(({ href, label, count, Icon, id }) => {
              const active = href === "/" ? pathname === "/" : pathname.startsWith(href);
              return (
                <Link
                  key={href}
                  id={id}
                  href={href}
                  title={count !== null ? `${label} (${count})` : label}
                  aria-current={active ? "page" : undefined}
                  onClick={() => setNavOpenedPath(null)}
                  className={`flex items-center gap-2.5 px-2.5 py-2 rounded-lg text-sm font-medium transition-colors min-w-0 whitespace-nowrap md:justify-center ${
                    navExpanded ? "lg:justify-start" : ""
                  } ${
                    active
                      ? "bg-primary text-on-primary shadow-xs"
                      : "text-muted hover:text-ink hover:bg-surface-card/60"
                  }`}
                >
                  <Icon className="w-4 h-4 flex-shrink-0" />
                  <span className={`truncate ${navExpanded ? "md:sr-only lg:not-sr-only" : "md:sr-only"}`}>
                    {label}
                  </span>
                  {count !== null && (
                    <span
                      className={`ml-auto px-2 py-0.5 text-xs rounded-full flex-shrink-0 ${
                        navExpanded ? "md:hidden lg:inline" : "md:hidden"
                      } ${
                        active
                          ? "bg-on-primary/20 text-on-primary"
                          : href === "/decisions" && count > 0
                            ? "bg-warning/20 text-warning font-semibold"
                            : "bg-surface-card text-muted"
                      }`}
                    >
                      {count}
                    </span>
                  )}
                </Link>
              );
            })}
          </div>
        </nav>

        <main className="flex-1 min-w-0">
          {showToolbar && (
            <div className="flex flex-col sm:flex-row items-stretch sm:items-center sm:justify-end gap-2.5 sm:gap-3 w-full mb-5 sm:mb-6">
              {!pathname.startsWith("/settings") && (
                <div className="relative w-full sm:w-64">
                  <Search className="w-4 h-4 absolute left-3 top-1/2 -translate-y-1/2 text-muted-soft pointer-events-none" />
                  <input
                    type="text"
                    value={searchQuery}
                    onChange={(e) => setSearchQuery(e.target.value)}
                    placeholder="Filter apps, IDs, profiles..."
                    className="w-full bg-surface-soft border border-hairline rounded-lg pl-9 pr-8 py-2 text-base sm:text-sm text-ink placeholder:text-muted-soft focus:outline-none focus:border-primary"
                  />
                  {searchQuery && (
                    <button
                      type="button"
                      onClick={() => setSearchQuery("")}
                      aria-label="Clear filter"
                      className="absolute right-2.5 top-1/2 -translate-y-1/2 text-muted hover:text-ink p-0.5"
                    >
                      <X className="w-3.5 h-3.5" />
                    </button>
                  )}
                </div>
              )}

              {pathname.startsWith("/sandboxes") && (
                <button
                  type="button"
                  onClick={openFreshLaunch}
                  className="inline-flex items-center justify-center px-3.5 py-2.5 sm:py-2 rounded-lg bg-primary hover:bg-primary-active text-on-primary text-sm font-medium transition-colors shadow-xs flex-shrink-0"
                >
                  <Plus className="w-4 h-4 mr-1.5" />
                  <span>Launch Sandbox</span>
                </button>
              )}
            </div>
          )}

          {children}
        </main>
      </div>
    </div>
  );
}
