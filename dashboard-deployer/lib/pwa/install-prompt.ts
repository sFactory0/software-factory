// The browser's install prompt, captured when this module loads so a prompt that fires before a component
// mounts is not lost (ADR 0213, 2026-12-18 amendment). Nothing here contacts the Deployment Backend or
// stores deployment data.

export interface BeforeInstallPromptEvent extends Event {
  prompt(): Promise<void>;
  readonly userChoice: Promise<{ outcome: "accepted" | "dismissed"; platform: string }>;
}

let deferredPrompt: BeforeInstallPromptEvent | null = null;
const listeners = new Set<() => void>();

function notify(): void {
  for (const listener of listeners) listener();
}

if (typeof window !== "undefined") {
  window.addEventListener("beforeinstallprompt", (event: Event) => {
    // Cancelling keeps Chromium from showing its own mini-infobar; the dashboard offers the button instead.
    event.preventDefault();
    deferredPrompt = event as BeforeInstallPromptEvent;
    notify();
  });
  window.addEventListener("appinstalled", () => {
    deferredPrompt = null;
    notify();
  });
}

export function hasNativeInstallPrompt(): boolean {
  return deferredPrompt !== null;
}

export function subscribeToInstallPrompt(listener: () => void): () => void {
  listeners.add(listener);
  return () => {
    listeners.delete(listener);
  };
}

/** Shows the browser's install dialog for the captured event. An event can be shown only once. */
export async function promptNativeInstall(): Promise<"accepted" | "dismissed" | "unavailable"> {
  const event = deferredPrompt;
  if (!event) return "unavailable";
  deferredPrompt = null;
  notify();
  try {
    await event.prompt();
  } catch {
    // The browser refused the prompt (for example, it was not triggered by a user gesture); the button is already gone.
    return "unavailable";
  }
  const { outcome } = await event.userChoice;
  return outcome;
}
