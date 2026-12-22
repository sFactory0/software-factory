import type { Metadata, Viewport } from "next";
import { AgentSessionHeartbeat } from "@/components/agent-session-heartbeat";
import { DashboardHost } from "@/components/dashboard-host";
import { InstanceRoleProvider } from "@/components/instance-role";
import { QuotaProvider } from "@/components/quota-provider";
import { DashboardShell } from "@/components/dashboard-shell";
import { ServiceWorkerRegistration } from "@/components/pwa/service-worker-registration";
import { loadWorkspaceEnv } from "@/lib/env";
import { buildFactoryExternalLinks } from "@/lib/factory-links";
import "./globals.css";

export const dynamic = "force-dynamic";

export const metadata: Metadata = {
  title: "Factory Dashboard",
  description:
    "Software Factory dashboard for Builder Workspaces, sandboxes, snapshots, and Scratchpad",
  applicationName: "Factory Dashboard",
  // iPhone and iPad home-screen apps take their name and touch icon from these tags, not from the manifest (ADR 0213).
  appleWebApp: { capable: true, title: "Factory", statusBarStyle: "default" },
  // Older iOS home-screen apps read only the Apple-prefixed name, which Next does not emit from `capable` (ADR 0213).
  other: { "apple-mobile-web-app-capable": "yes" },
  icons: { apple: "/icons/apple-touch-icon.png" },
};

export const viewport: Viewport = {
  width: "device-width",
  initialScale: 1,
  viewportFit: "cover",
  themeColor: "#f5f0e8",
};

export default function RootLayout({
  children,
}: {
  children: React.ReactNode;
}) {
  loadWorkspaceEnv();
  const externalLinks = buildFactoryExternalLinks(process.env.APPS_BASE_DOMAIN);
  const instanceRole =
    process.env.FACTORY_INSTANCE_ROLE?.trim().toLowerCase() === "staging"
      ? "staging"
      : "live";

  return (
    <html lang="en" className="h-full bg-canvas text-ink">
      <body className="min-h-full font-sans antialiased bg-canvas text-ink selection:bg-primary selection:text-on-primary">
        <ServiceWorkerRegistration />
        <AgentSessionHeartbeat />
        <InstanceRoleProvider role={instanceRole}>
          <DashboardHost>
            <QuotaProvider>
              <DashboardShell externalLinks={externalLinks}>{children}</DashboardShell>
            </QuotaProvider>
          </DashboardHost>
        </InstanceRoleProvider>
      </body>
    </html>
  );
}
