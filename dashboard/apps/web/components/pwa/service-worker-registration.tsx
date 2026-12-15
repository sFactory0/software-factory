"use client";

import { useEffect } from "react";

/**
 * Registers the offline-page service worker (ADR 0213). It runs in production over a secure origin only;
 * the dashboard works without it, so a refused registration is reported and nothing else changes.
 */
export function ServiceWorkerRegistration() {
  useEffect(() => {
    if (process.env.NODE_ENV !== "production") return;
    if (!window.isSecureContext || !("serviceWorker" in navigator)) return;
    navigator.serviceWorker
      .register("/sw.js", { scope: "/", updateViaCache: "none" })
      .catch((error: unknown) => {
        console.warn("Factory Dashboard offline page is unavailable:", error);
      });
  }, []);
  return null;
}
