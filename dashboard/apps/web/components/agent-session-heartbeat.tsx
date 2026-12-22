"use client";

import { useEffect } from "react";
import {
  AGENT_SESSION_ACTIVE_COOKIE,
  AGENT_SESSION_COOKIE_PATH,
} from "@/lib/agent-session";

const RENEWAL_INTERVAL_MS = 5 * 60 * 1000;

function activeCookiePresent(): boolean {
  return document.cookie
    .split(";")
    .some((part) => part.trim() === `${AGENT_SESSION_ACTIVE_COOKIE}=1`);
}

/**
 * Renews an Agent Session while its non-secret hint cookie is present (ADR 0232).
 * The backend enforces revocation and the workflow deadline; password users make no renewal calls.
 */
export function AgentSessionHeartbeat() {
  useEffect(() => {
    if (!activeCookiePresent()) return;
    let stopped = false;
    let timer: number | undefined;

    const stop = () => {
      stopped = true;
      if (timer !== undefined) window.clearInterval(timer);
      document.cookie = `${AGENT_SESSION_ACTIVE_COOKIE}=; Max-Age=0; path=${AGENT_SESSION_COOKIE_PATH}`;
    };

    const refresh = async () => {
      if (stopped) return;
      try {
        const response = await fetch("/api/agent-session/refresh", {
          method: "POST",
          credentials: "same-origin",
          cache: "no-store",
        });
        if (response.status === 401 || response.status === 403) stop();
      } catch {
        // Keep the current session until the next interval; the backend expiry remains the backstop.
      }
    };

    timer = window.setInterval(() => void refresh(), RENEWAL_INTERVAL_MS);
    const onVisibilityChange = () => {
      if (document.visibilityState === "visible") void refresh();
    };
    document.addEventListener("visibilitychange", onVisibilityChange);
    return () => {
      stopped = true;
      if (timer !== undefined) window.clearInterval(timer);
      document.removeEventListener("visibilitychange", onVisibilityChange);
    };
  }, []);

  return null;
}
