"use client";

import { useCallback, useEffect, useRef, useState } from "react";
import type { TailscaleScan, TailscaleStatus } from "@dashboard/types";
import { tailscaleApi, type TailscaleApi } from "@/lib/tailscale-api";

type Action = "login" | "joining" | "installing" | "checking" | "scanning";

/** The Tailscale account connection, Factory Host enrollment, and device scan. */
export function useTailscale(api: TailscaleApi = tailscaleApi) {
  const [status, setStatus] = useState<TailscaleStatus | null>(null);
  const [scanResult, setScanResult] = useState<TailscaleScan | null>(null);
  const [loading, setLoading] = useState(true);
  const [busy, setBusy] = useState<Action | null>(null);
  const [error, setError] = useState<string | null>(null);
  const live = useRef(true);

  useEffect(() => {
    live.current = true;
    const controller = new AbortController();
    void api.get(controller.signal).then(
      (result) => {
        if (!live.current || controller.signal.aborted) return;
        setStatus(result);
        setLoading(false);
      },
      (cause: unknown) => {
        if (!live.current || controller.signal.aborted) return;
        setError(cause instanceof Error ? cause.message : "Tailscale could not be loaded.");
        setLoading(false);
      },
    );
    return () => {
      live.current = false;
      controller.abort();
    };
  }, [api]);

  const act = useCallback(async (action: Action, call: () => Promise<TailscaleStatus>) => {
    if (busy) return null;
    setBusy(action);
    setError(null);
    try {
      const result = await call();
      if (live.current) setStatus(result);
      return result;
    } catch (cause) {
      if (live.current) setError(cause instanceof Error ? cause.message : "The Tailscale action failed.");
      return null;
    } finally {
      if (live.current) setBusy(null);
    }
  }, [busy]);

  const checkHost = useCallback(() => act("checking", () => api.checkHost()), [act, api]);
  const installHost = useCallback(() => act("installing", () => api.installHost()), [act, api]);
  const loginHost = useCallback((hostname: string, tag: string) =>
    act("login", () => api.loginHost(hostname.trim() || "software-factory", tag.trim())), [act, api]);
  const joinHost = useCallback((authKey: string, hostname: string) =>
    act("joining", () => api.joinHost(authKey.trim(), hostname.trim() || "software-factory")), [act, api]);

  const runScan = useCallback(async () => {
    if (busy) return null;
    setBusy("scanning");
    setError(null);
    try {
      const result = await api.scan();
      if (live.current) {
        setScanResult(result);
        setStatus((current) => current ? { ...current, host: result.host, scanned_at: result.scanned_at } : current);
      }
      return result;
    } catch (cause) {
      if (live.current) setError(cause instanceof Error ? cause.message : "Tailscale devices could not be scanned.");
      return null;
    } finally {
      if (live.current) setBusy(null);
    }
  }, [api, busy]);

  return {
    status,
    scanResult,
    loading,
    busy,
    error,
    checkHost,
    installHost,
    loginHost,
    joinHost,
    scan: runScan,
  };
}

export type TailscaleState = ReturnType<typeof useTailscale>;
