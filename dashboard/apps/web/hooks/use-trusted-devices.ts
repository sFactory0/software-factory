"use client";

import { useCallback, useEffect, useRef, useState } from "react";
import type { TrustedDevice, TrustedDeviceAvailable, TrustedDeviceProbe } from "@dashboard/types";
import { trustedDevicesApi, type TrustedDevicesApi } from "@/lib/trusted-devices-api";

type Action = "install" | "test" | "refresh" | "remove";

/** Trusted Devices: probing a Pairing URL, installing access, and rechecking or removing it. */
export function useTrustedDevices(api: TrustedDevicesApi = trustedDevicesApi) {
  const [devices, setDevices] = useState<TrustedDevice[]>([]);
  const [available, setAvailable] = useState<TrustedDeviceAvailable | null>(null);
  const [pending, setPending] = useState<TrustedDeviceProbe | null>(null);
  const [loading, setLoading] = useState(true);
  const [probing, setProbing] = useState(false);
  const [connecting, setConnecting] = useState(false);
  const [busy, setBusy] = useState<Record<string, Action>>({});
  const [confirmRemove, setConfirmRemove] = useState<string | null>(null);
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
      const startedAt = revision.current;
      void api.list(controller.signal).then(
        (result) => {
          if (!live.current || controller.signal.aborted || id !== requestId.current) return;
          if (startedAt === revision.current && locks.current.size === 0) {
            setDevices(result.devices);
            setAvailable(result.available);
            const recoverable = [...result.devices].reverse().find(
              (device) => device.status === "pending" || device.access_state === "partial",
            );
            setPending(recoverable ? { device: recoverable, available: result.available } : null);
            setLoadError(null);
          }
          setLoading(false);
        },
        (cause: unknown) => {
          if (!live.current || controller.signal.aborted || id !== requestId.current) return;
          setLoadError(cause instanceof Error ? cause.message : "Trusted Devices could not be loaded.");
          setLoading(false);
        },
      );
    };
    run();
    return () => {
      live.current = false;
      controller.abort();
    };
  }, [api]);

  const replace = useCallback((device: TrustedDevice) => {
    setDevices((current) => {
      const next = current.filter((item) => item.id !== device.id);
      return [device, ...next];
    });
    setPending((current) => {
      if (current?.device.id !== device.id) return current;
      return device.access_state === "installed" ? null : { ...current, device };
    });
  }, []);

  const probe = useCallback(async (pairingUrl: string, tailscaleDeviceId?: string) => {
    if (probing) return false;
    setProbing(true);
    revision.current++;
    setError(null);
    try {
      const result = await api.probe(pairingUrl.trim(), tailscaleDeviceId);
      if (live.current) {
        setPending(result);
        setAvailable(result.available);
        setDevices((current) => [result.device, ...current.filter((item) => item.id !== result.device.id)]);
      }
      return true;
    } catch (cause) {
      if (live.current) setError(cause instanceof Error ? cause.message : "The device could not be reached.");
      return false;
    } finally {
      revision.current++;
      if (live.current) setProbing(false);
    }
  }, [api, probing]);

  const connect = useCallback(async (deviceId: string, user: string) => {
    if (connecting) return false;
    setConnecting(true);
    revision.current++;
    setError(null);
    try {
      const result = await api.connect(deviceId, user.trim());
      if (live.current) {
        setPending(result);
        setAvailable(result.available);
        setDevices((current) => [result.device, ...current.filter((item) => item.id !== result.device.id)]);
      }
      return true;
    } catch (cause) {
      if (live.current) setError(cause instanceof Error ? cause.message : "The device could not be connected.");
      return false;
    } finally {
      revision.current++;
      if (live.current) setConnecting(false);
    }
  }, [api, connecting]);

  const act = useCallback(async (deviceId: string, action: Action) => {
    if (locks.current.has(deviceId)) return;
    locks.current.add(deviceId);
    revision.current++;
    setBusy((current) => ({ ...current, [deviceId]: action }));
    setError(null);
    try {
      if (action === "remove") {
        await api.remove(deviceId);
        if (live.current) {
          setDevices((current) => current.filter((item) => item.id !== deviceId));
          setPending((current) => (current?.device.id === deviceId ? null : current));
        }
        return;
      }
      const device = action === "install" ? await api.install(deviceId)
        : action === "test" ? await api.test(deviceId) : await api.refresh(deviceId);
      if (live.current) replace(device);
    } catch (cause) {
      if (live.current) setError(cause instanceof Error ? cause.message : "The device action failed.");
      try {
        const result = await api.list();
        if (live.current) {
          setDevices(result.devices);
          setAvailable(result.available);
          const recoverable = [...result.devices].reverse().find(
            (device) => device.status === "pending" || device.access_state === "partial",
          );
          setPending(recoverable ? { device: recoverable, available: result.available } : null);
        }
      } catch {
        // The original action error is the useful one; a stale list can wait for the next probe.
      }
    } finally {
      locks.current.delete(deviceId);
      revision.current++;
      if (live.current) {
        setBusy((current) => {
          const next = { ...current };
          delete next[deviceId];
          return next;
        });
      }
    }
  }, [api, replace]);

  const dismiss = useCallback(async (deviceId: string) => {
    await act(deviceId, "remove");
  }, [act]);

  return {
    devices: devices.filter((device) => device.status !== "pending" && device.id !== pending?.device.id),
    pending,
    available,
    loading,
    probing,
    connecting,
    busy,
    confirmRemove,
    error: error ?? loadError,
    setConfirmRemove,
    probe,
    connect,
    dismiss,
    install: (id: string) => act(id, "install"),
    test: (id: string) => act(id, "test"),
    refresh: (id: string) => act(id, "refresh"),
    remove: (id: string) => act(id, "remove"),
  };
}
