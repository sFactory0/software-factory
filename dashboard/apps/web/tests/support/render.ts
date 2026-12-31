import { createElement, type ReactElement } from "react";
import { renderToStaticMarkup } from "react-dom/server";
import { DashboardContext } from "@/hooks/use-dashboard";
import { DialogsContext, type Dialogs } from "@/hooks/use-dialogs";
import { createDashboard, type Dashboard } from "@/lib/dashboard";

/** Dialog openers that do nothing, for pages rendered outside DialogHost. */
export const noopDialogs: Dialogs = {
  openFreshLaunch: () => undefined,
  openSnapshot: () => undefined,
  openLaunchFromSnapshot: () => undefined,
  openT3Links: () => undefined,
  openSshConnections: () => undefined,
  openSandboxContext: () => undefined,
  openT3Favorites: () => undefined,
  openHostT3Links: () => undefined,
};

/**
 * Server-render an element inside real dashboard modules (seed them through `createDashboard`).
 * Effects do not run, so this mounts the thin hook wiring and shows what the seeded state renders.
 */
export function renderWithDashboard(
  element: ReactElement,
  dashboard: Dashboard = createDashboard(),
  dialogs: Dialogs = noopDialogs,
): string {
  return renderToStaticMarkup(
    createElement(
      DashboardContext.Provider,
      { value: dashboard },
      createElement(DialogsContext.Provider, { value: dialogs }, element),
    ),
  );
}

export function deferred<T>() {
  let resolve!: (value: T) => void;
  let reject!: (error: unknown) => void;
  const promise = new Promise<T>((done, fail) => {
    resolve = done;
    reject = fail;
  });
  return { promise, resolve, reject };
}
