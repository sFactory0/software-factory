"use client";

import { useEffect, useState, type ReactNode } from "react";
import { usePathname, useRouter } from "next/navigation";
import { DialogHost } from "@/components/dialog-host";
import { FeedbackViewport } from "@/components/feedback-viewport";
import { DashboardContext } from "@/hooks/use-dashboard";
import { createDashboard, windowBrowser, type Dashboard } from "@/lib/dashboard";

/**
 * The one React adapter for the dashboard modules: creates them, keeps the Route in step with
 * the router, starts and stops them with the page, and renders the shared viewports.
 */
export function DashboardHost({
  children,
  dashboard: provided,
}: {
  children: ReactNode;
  /** A prebuilt dashboard, for tests. */
  dashboard?: Dashboard;
}) {
  const router = useRouter();
  const pathname = usePathname();
  const [dashboard] = useState(
    () => provided ?? createDashboard({ path: pathname, browser: windowBrowser }),
  );

  useEffect(() => {
    dashboard.route.set(pathname);
  }, [dashboard, pathname]);

  useEffect(() => dashboard.start(), [dashboard]);

  // Old `#sandboxes`-style bookmarks land on the matching route.
  useEffect(() => {
    const hash = window.location.hash.replace(/^#/, "");
    const search = window.location.search;
    if (hash === "sandboxes" || hash === "snapshots" || hash === "scratchpad") {
      router.replace(`/${hash}${search}`);
    } else if (hash === "builder") {
      // The Builder is retired (ADR 0239): its bookmark lands on Sandboxes, the page the landing route redirects to.
      router.replace(`/sandboxes${search}`);
    }
  }, [router]);

  return (
    <DashboardContext.Provider value={dashboard}>
      <DialogHost>{children}</DialogHost>
      <FeedbackViewport />
    </DashboardContext.Provider>
  );
}
