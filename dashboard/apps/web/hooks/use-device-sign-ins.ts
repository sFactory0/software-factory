"use client";

import { useCallback, useEffect, useRef, useState } from "react";
import type { DeviceSignIn, DeviceSignInHost } from "@dashboard/types";
import { deviceSignInsApi, type DeviceSignInsApi } from "@/lib/device-sign-ins-api";

type DeviceAction = "refresh" | "login" | "complete" | "cancel" | "signOut" | "remove";

/** Local lifecycle is intentionally independent of Modal Profile and host-held Sign-in state. */
export function useDeviceSignIns(api: DeviceSignInsApi = deviceSignInsApi) {
  const [devices, setDevices] = useState<DeviceSignIn[]>([]);
  const [hosts, setHosts] = useState<DeviceSignInHost[] | null>(null);
  const [loading, setLoading] = useState(true);
  const [discovering, setDiscovering] = useState(false);
  const [enrolling, setEnrolling] = useState<Record<string, boolean>>({});
  const [busy, setBusy] = useState<Record<string, DeviceAction>>({});
  const [error, setError] = useState<string | null>(null);
  const [loadError, setLoadError] = useState<string | null>(null);
  const live = useRef(true);
  const revision = useRef(0);
  const requestId = useRef(0);
  const locks = useRef(new Set<string>());

  useEffect(() => {
    live.current = true;
    const controller = new AbortController();
    const run = () => {
      const id = ++requestId.current;
      const startedAtRevision = revision.current;
      const currentAttempt = (cb: () => void) => {
        if (!controller.signal.aborted && live.current && id === requestId.current) cb();
      };
      void api.list(controller.signal).then(
        (result) => {
          currentAttempt(() => {
            if (startedAtRevision === revision.current && locks.current.size === 0) {
              setDevices(result.devices);
              setLoadError(null);
            }
            setLoading(false);
          });
        },
        (cause: unknown) => {
          currentAttempt(() => {
            if (startedAtRevision === revision.current) {
              setLoadError(cause instanceof Error ? cause.message : "Device Sign-ins could not be loaded.");
            }
            setLoading(false);
          });
        },
      );
    };
    run();
    const poll = setInterval(run, 5000);
    return () => {
      live.current = false;
      controller.abort();
      clearInterval(poll);
    };
  }, [api]);

  const discover = useCallback(async () => {
    if (discovering) return;
    setDiscovering(true);
    setError(null);
    try {
      const result = await api.discover();
      if (live.current) setHosts(result.hosts);
    } catch (cause) {
      if (live.current) setError(cause instanceof Error ? cause.message : "T3 Connect host discovery failed.");
    } finally {
      if (live.current) setDiscovering(false);
    }
  }, [api, discovering]);

  const enroll = useCallback(async (host: DeviceSignInHost) => {
    if (locks.current.has(`host:${host.environment_id}`)) return;
    const lock = `host:${host.environment_id}`;
    locks.current.add(lock);
    setEnrolling((current) => ({ ...current, [host.environment_id]: true }));
    revision.current++;
    setError(null);
    try {
      const device = await api.enroll(host.environment_id);
      revision.current++;
      if (live.current) setDevices((current) => [device, ...current.filter((item) => item.id !== device.id)]);
      if (live.current) setHosts((current) => current?.filter((item) => item.environment_id !== host.environment_id) ?? null);
    } catch (cause) {
      if (live.current) setError(cause instanceof Error ? cause.message : "Device enrollment failed.");
    } finally {
      locks.current.delete(lock);
      revision.current++;
      if (live.current) setEnrolling((current) => {
        const next = { ...current };
        delete next[host.environment_id];
        return next;
      });
    }
  }, [api]);

  const act = useCallback(async (deviceId: string, action: DeviceAction, ...args: string[]) => {
    if (locks.current.has(deviceId)) return;
    locks.current.add(deviceId);
    revision.current++;
    setBusy((current) => ({ ...current, [deviceId]: action }));
    setError(null);
    try {
      let device: DeviceSignIn;
      switch (action) {
        case "refresh": device = await api.refresh(deviceId); break;
        case "login": device = await api.login(deviceId, args[0], args[1] === "replace"); break;
        case "complete": device = await api.complete(deviceId, args[0], args[1]); break;
        case "cancel": device = await api.cancel(deviceId, args[0]); break;
        case "signOut": device = await api.signOut(deviceId, args[0]); break;
        case "remove": device = await api.remove(deviceId); break;
      }
      if (live.current) setDevices((current) => current.map((item) => item.id === deviceId ? device : item));
    } catch (cause) {
      if (live.current) setError(cause instanceof Error ? cause.message : "Device action failed.");
    } finally {
      locks.current.delete(deviceId);
      revision.current++;
      if (live.current) setBusy((current) => {
        const next = { ...current };
        delete next[deviceId];
        return next;
      });
    }
  }, [api]);

  return { devices, hosts, loading, discovering, enrolling, busy, error: error ?? loadError, discover, enroll, refresh: (id: string) => act(id, "refresh"), login: (id: string, instance: string, replace = false) => act(id, "login", instance, replace ? "replace" : ""), complete: (id: string, attempt: string, callback: string) => act(id, "complete", attempt, callback), cancel: (id: string, attempt: string) => act(id, "cancel", attempt), signOut: (id: string, instance: string) => act(id, "signOut", instance), remove: (id: string) => act(id, "remove") };
}
