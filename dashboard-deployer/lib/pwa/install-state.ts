// Which install affordance the Deployment Dashboard shows in this browser (ADR 0213, 2026-12-18 amendment).
// Pure: the caller reads the browser values and passes them in, so every platform rule is testable without a window.

/**
 * "native-prompt": the browser offered an install prompt that the dashboard can trigger.
 * "ios-share-sheet": iPhone and iPad have no install prompt; Share → Add to Home Screen installs.
 * "safari-dock": macOS Safari installs through its File menu.
 * "none": no install affordance (already installed, or a browser that cannot install this app).
 */
export type InstallGuidance = "native-prompt" | "ios-share-sheet" | "safari-dock" | "none";

export interface InstallEnvironment {
  /** The page is already running in an installed window. */
  standalone: boolean;
  userAgent: string;
  /** `navigator.maxTouchPoints`: iPadOS reports a desktop Safari user agent, and only touch reveals it. */
  maxTouchPoints: number;
  /** A `beforeinstallprompt` event was captured and has not been used. */
  nativePromptAvailable: boolean;
}

const IOS_DEVICE = /iPhone|iPod|iPad/;
const MAC_DESKTOP = /Macintosh/;
// Safari's user agent also contains "Safari" on Chromium, Edge, Opera, Firefox, and Android browsers.
const NOT_SAFARI = /Chrome|Chromium|CriOS|Edg|OPR|Firefox|FxiOS|Android/;

export function installGuidanceFor(environment: InstallEnvironment): InstallGuidance {
  if (environment.standalone) return "none";
  if (environment.nativePromptAvailable) return "native-prompt";
  const { userAgent } = environment;
  const isIpadOs = MAC_DESKTOP.test(userAgent) && environment.maxTouchPoints > 1;
  if (IOS_DEVICE.test(userAgent) || isIpadOs) return "ios-share-sheet";
  if (MAC_DESKTOP.test(userAgent) && /Safari\//.test(userAgent) && !NOT_SAFARI.test(userAgent)) {
    return "safari-dock";
  }
  return "none";
}

/** Installed windows report `display-mode: standalone`; iOS home-screen apps also set `navigator.standalone`. */
export function isStandaloneDisplay(input: {
  displayModeStandalone: boolean;
  navigatorStandalone?: boolean;
}): boolean {
  return input.displayModeStandalone || input.navigatorStandalone === true;
}
