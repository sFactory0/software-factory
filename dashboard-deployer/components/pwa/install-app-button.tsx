"use client";

import { useEffect, useRef, useState, useSyncExternalStore } from "react";
import { Download } from "lucide-react";
import {
  hasNativeInstallPrompt,
  promptNativeInstall,
  subscribeToInstallPrompt,
} from "@/lib/pwa/install-prompt";
import {
  installGuidanceFor,
  isStandaloneDisplay,
  type InstallGuidance,
} from "@/lib/pwa/install-state";

const PLATFORM_STEPS = {
  "ios-share-sheet": "Tap Share in Safari, then Add to Home Screen.",
  "safari-dock": "Choose File > Add to Dock.",
} as const;

const BUTTON_CLASS =
  "inline-flex items-center gap-1.5 px-2.5 py-1.5 rounded-lg bg-canvas hover:bg-surface-card border border-hairline text-xs sm:text-sm font-medium text-ink transition-colors flex-shrink-0";

/** The guidance this browser shows now. A string, so the store snapshot is stable between renders. */
function currentGuidance(): InstallGuidance {
  const { standalone } = navigator as Navigator & { standalone?: boolean };
  return installGuidanceFor({
    standalone: isStandaloneDisplay({
      displayModeStandalone: window.matchMedia("(display-mode: standalone)").matches,
      navigatorStandalone: standalone,
    }),
    userAgent: navigator.userAgent,
    maxTouchPoints: navigator.maxTouchPoints,
    nativePromptAvailable: hasNativeInstallPrompt(),
  });
}

// The server render and the first client render show nothing; the browser's guidance appears after hydration.
const noGuidance = (): InstallGuidance => "none";

/**
 * The header's install affordance (ADR 0213, 2026-12-18 amendment). Where the browser offers an install prompt it
 * starts that prompt; on iPhone, iPad, and macOS Safari it shows the steps. It renders nothing in an installed window.
 */
export function InstallAppButton() {
  const guidance = useSyncExternalStore(subscribeToInstallPrompt, currentGuidance, noGuidance);
  const [stepsOpen, setStepsOpen] = useState(false);
  const wrapperRef = useRef<HTMLDivElement | null>(null);

  useEffect(() => {
    if (!stepsOpen) return;
    function handlePointerDown(event: PointerEvent) {
      if (wrapperRef.current && !wrapperRef.current.contains(event.target as Node)) {
        setStepsOpen(false);
      }
    }
    function handleKeyDown(event: KeyboardEvent) {
      if (event.key === "Escape") setStepsOpen(false);
    }
    document.addEventListener("pointerdown", handlePointerDown);
    document.addEventListener("keydown", handleKeyDown);
    return () => {
      document.removeEventListener("pointerdown", handlePointerDown);
      document.removeEventListener("keydown", handleKeyDown);
    };
  }, [stepsOpen]);

  if (guidance === "none") return null;

  const label = "Install app";
  const icon = <Download className="w-3.5 h-3.5 text-primary flex-shrink-0" aria-hidden="true" />;

  if (guidance === "native-prompt") {
    return (
      <button
        type="button"
        onClick={() => void promptNativeInstall()}
        aria-label={label}
        title={label}
        className={BUTTON_CLASS}
      >
        {icon}
        <span className="hidden sm:inline">{label}</span>
      </button>
    );
  }

  return (
    <div ref={wrapperRef} className="relative flex-shrink-0">
      <button
        type="button"
        aria-haspopup="dialog"
        aria-expanded={stepsOpen}
        aria-label={label}
        title={label}
        onClick={() => setStepsOpen((open) => !open)}
        className={BUTTON_CLASS}
      >
        {icon}
        <span className="hidden sm:inline">{label}</span>
      </button>
      {stepsOpen && (
        <div
          role="dialog"
          aria-label="Install Deployment Dashboard"
          className="absolute right-0 mt-2 w-64 max-w-[calc(100vw-1.5rem)] rounded-xl bg-canvas border border-hairline shadow-xl p-3 text-sm text-body z-40"
        >
          <p className="font-semibold text-ink">Install Deployment Dashboard</p>
          <p className="mt-1">{PLATFORM_STEPS[guidance]}</p>
        </div>
      )}
    </div>
  );
}
