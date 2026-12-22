"use client";

import Link from "next/link";
import { SetupChecklist } from "@/components/setup/setup-checklist";
import { GitHubAccessCard } from "@/components/settings/github-access-card";
import { ModalProfilesCard } from "@/components/settings/modal-profiles-card";
import { ProvidersSection } from "@/components/settings/providers-section";
import { SettingsDraftsProvider } from "@/components/settings/settings-drafts";

interface SetupStep {
  number: number;
  title: string;
  detail: string;
  /** Only the last step leads away; the first two are answered by the cards below. */
  href?: string;
}

const STEPS: readonly SetupStep[] = [
  {
    number: 1,
    title: "Connect Modal",
    detail: "Sandboxes run on Modal, so add a Modal Profile once.",
  },
  {
    number: 2,
    title: "Connect a GitHub organization and providers",
    detail: "Create a Factory GitHub App for one organization, or import existing App credentials. No GitHub token is needed.",
  },
  {
    number: 3,
    title: "Open Sandboxes",
    detail: "Launch a Development Sandbox for a repository from the Sandboxes page.",
    href: "/sandboxes",
  },
];

/**
 * First-run onboarding at `/setup` (an installer opens it after first install). It is a guide, not a
 * second Settings page: it reuses the real Connections and Providers sections, so there is one set of
 * forms and one save path, and the existing Setup Checklist says what is still missing.
 */
export function SetupPage() {
  return (
    <div className="space-y-6 sm:space-y-8">
      <header className="space-y-2">
        <h1 className="text-2xl font-bold tracking-tight text-ink sm:text-3xl">Welcome to your Factory</h1>
        <p className="max-w-3xl text-sm text-muted sm:text-base">
          This Factory runs on this computer. Connect the accounts you already use; sandboxes run on Modal.
        </p>
      </header>

      <section aria-label="Getting started" className="space-y-3">
        <ol className="grid grid-cols-1 gap-3 sm:grid-cols-3">
          {STEPS.map((step) => (
            <li
              key={step.number}
              className="flex min-w-0 gap-3 rounded-xl border border-hairline bg-surface-soft p-3 shadow-sm sm:p-4"
            >
              <span
                aria-hidden="true"
                className="flex h-7 w-7 shrink-0 items-center justify-center rounded-full bg-primary/12 text-sm font-semibold text-primary-active"
              >
                {step.number}
              </span>
              <div className="min-w-0 space-y-1">
                <p className="text-sm font-semibold text-ink">
                  {step.href ? (
                    <Link
                      href={step.href}
                      className="underline decoration-primary/40 underline-offset-2 hover:text-primary-active focus-visible:outline-2 focus-visible:outline-offset-2 focus-visible:outline-primary"
                    >
                      {step.title}
                    </Link>
                  ) : (
                    step.title
                  )}
                </p>
                <p className="text-xs text-muted sm:text-sm">{step.detail}</p>
              </div>
            </li>
          ))}
        </ol>
      </section>

      <SetupChecklist />

      <SettingsDraftsProvider>
        <section aria-labelledby="setup-accounts-title" className="space-y-6 sm:space-y-8">
          <div className="space-y-1.5">
            <h2 id="setup-accounts-title" className="text-lg font-bold tracking-tight text-ink sm:text-xl">
              Connect your accounts
            </h2>
            <p className="max-w-3xl text-sm text-muted">
              These are the same cards as Factory Settings. Each one saves on its own; there is no separate step to finish.
            </p>
          </div>

          <section aria-labelledby="setup-foundations-title" className="space-y-4">
            <div className="space-y-1">
              <h3 id="setup-foundations-title" className="text-base font-semibold text-ink">
                Modal and GitHub Organization
              </h3>
              <p className="text-sm text-muted">
                Modal runs your Development Sandboxes. The GitHub Organization Connection lets the Factory read the
                selected repositories and open pull requests through a short-lived App installation token.
              </p>
            </div>
            <ModalProfilesCard />
            <GitHubAccessCard />
          </section>

          <ProvidersSection tabHref={(id) => `/setup?provider=${encodeURIComponent(id)}`} />

          <p className="text-xs text-muted sm:text-sm">
            Vercel, the Factory Host connection, the Cloudflare tunnel, and the Resource Plane are optional and live under{" "}
            <Link href="/settings?section=connections" className="text-primary-active hover:underline">
              All settings → Connections
            </Link>
            .
          </p>
        </section>
      </SettingsDraftsProvider>

      <footer className="flex flex-wrap items-center gap-x-5 gap-y-2 border-t border-hairline pt-4 text-sm">
        <Link
          href="/settings"
          className="text-primary-active underline-offset-2 hover:underline focus-visible:outline-2 focus-visible:outline-offset-2 focus-visible:outline-primary"
        >
          All settings
        </Link>
        <Link
          href="/sandboxes"
          className="text-primary-active underline-offset-2 hover:underline focus-visible:outline-2 focus-visible:outline-offset-2 focus-visible:outline-primary"
        >
          Skip to Sandboxes
        </Link>
      </footer>
    </div>
  );
}
