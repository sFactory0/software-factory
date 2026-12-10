import type { Metadata, Viewport } from "next";
import { DashboardHost } from "@/components/dashboard-host";
import { InstanceRoleProvider } from "@/components/instance-role";
import { QuotaProvider } from "@/components/quota-provider";
import { DashboardShell } from "@/components/dashboard-shell";
import { loadWorkspaceEnv } from "@/lib/env";
import { buildFactoryExternalLinks } from "@/lib/factory-links";
import "./globals.css";

export const dynamic = "force-dynamic";

export const metadata: Metadata = {
  title: "Factory Dashboard",
  description:
    "Software Factory dashboard for Builder Workspaces, sandboxes, snapshots, and Scratchpad",
};

export const viewport: Viewport = {
  width: "device-width",
  initialScale: 1,
  viewportFit: "cover",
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
