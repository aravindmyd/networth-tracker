/** In-app PWA install helpers: beforeinstallprompt capture, platform detection and dismissal. */

export interface BeforeInstallPromptEvent extends Event {
  prompt: () => Promise<void>;
  readonly userChoice: Promise<{ outcome: 'accepted' | 'dismissed'; platform: string }>;
}

export interface InstallNavigator {
  standalone?: boolean;
  userAgent?: string;
  platform?: string;
  maxTouchPoints?: number;
}

export interface InstallEnvironment {
  navigator?: InstallNavigator | null;
  matchMedia?: ((query: string) => { matches: boolean }) | null;
}

export interface StorageLike {
  getItem(key: string): string | null;
  setItem(key: string, value: string): void;
  removeItem(key: string): void;
}

export interface PromptWindowLike {
  addEventListener(type: string, listener: (event: Event) => void): void;
  removeEventListener(type: string, listener: (event: Event) => void): void;
}

export type InstallOutcome = 'accepted' | 'dismissed' | 'unavailable';

export interface InstallPromptResult {
  outcome: InstallOutcome;
  platform?: string;
}

export const INSTALL_DISMISS_KEY = 'wt:pwa-install-dismissed-at';
export const INSTALL_DISMISS_DAYS = 30;
export const INSTALL_DISMISS_MS = INSTALL_DISMISS_DAYS * 24 * 60 * 60 * 1000;

function defaultNavigator(): InstallNavigator | null {
  return typeof navigator !== 'undefined'
    ? (navigator as unknown as InstallNavigator)
    : null;
}

function defaultMatchMedia(): ((query: string) => { matches: boolean }) | null {
  if (typeof window === 'undefined' || typeof window.matchMedia !== 'function') {
    return null;
  }
  return (query) => window.matchMedia(query);
}

function defaultStorage(): StorageLike | null {
  try {
    if (typeof window !== 'undefined' && window.localStorage) {
      return window.localStorage;
    }
  } catch {
    // Storage can throw in restricted browsing modes.
  }
  return null;
}

function defaultWindow(): PromptWindowLike | null {
  return typeof window !== 'undefined' ? (window as unknown as PromptWindowLike) : null;
}

/** True when the app is running as an installed/standalone PWA. */
export function isStandalone(env: InstallEnvironment = {}): boolean {
  const nav = env.navigator === undefined ? defaultNavigator() : env.navigator;
  if (nav?.standalone === true) return true;
  const matchMedia = env.matchMedia === undefined ? defaultMatchMedia() : env.matchMedia;
  if (!matchMedia) return false;
  try {
    return Boolean(matchMedia('(display-mode: standalone)').matches);
  } catch {
    return false;
  }
}

/** True on iPhone, iPad and iPod (including iPadOS desktop-mode user agents). */
export function isIOS(env: InstallEnvironment = {}): boolean {
  const nav = env.navigator === undefined ? defaultNavigator() : env.navigator;
  if (!nav) return false;
  const userAgent = nav.userAgent ?? '';
  if (/iPad|iPhone|iPod/.test(userAgent)) return true;
  return nav.platform === 'MacIntel' && (nav.maxTouchPoints ?? 0) > 1;
}

/** True while an explicit "Not now" dismissal is within its 30-day window. */
export function isInstallDismissed(
  storage: StorageLike | null = defaultStorage(),
  now: number = Date.now(),
): boolean {
  if (!storage) return false;
  let raw: string | null = null;
  try {
    raw = storage.getItem(INSTALL_DISMISS_KEY);
  } catch {
    return false;
  }
  if (!raw) return false;
  const dismissedAt = Number(raw);
  if (!Number.isFinite(dismissedAt) || dismissedAt <= 0) return false;
  if (now - dismissedAt < INSTALL_DISMISS_MS) return true;
  try {
    storage.removeItem(INSTALL_DISMISS_KEY);
  } catch {
    // Ignore storage failures; the dismissal has still expired.
  }
  return false;
}

/** Remember a dismissal for 30 days. */
export function dismissInstall(
  storage: StorageLike | null = defaultStorage(),
  now: number = Date.now(),
): void {
  if (!storage) return;
  try {
    storage.setItem(INSTALL_DISMISS_KEY, String(now));
  } catch {
    // Ignore storage failures; the card simply stays available.
  }
}

export interface InstallPromptController {
  init(): () => void;
  canInstall(): boolean;
  promptInstall(): Promise<InstallPromptResult>;
  subscribe(listener: () => void): () => void;
}

export function createInstallPromptController(
  win: PromptWindowLike | null = defaultWindow(),
): InstallPromptController {
  let deferred: BeforeInstallPromptEvent | null = null;
  let prompting = false;
  let initialized = false;
  const listeners = new Set<() => void>();

  function notify(): void {
    for (const listener of [...listeners]) listener();
  }

  function onBeforeInstallPrompt(event: Event): void {
    if (typeof (event as BeforeInstallPromptEvent).prompt !== 'function') return;
    event.preventDefault();
    deferred = event as BeforeInstallPromptEvent;
    notify();
  }

  function onAppInstalled(): void {
    if (deferred === null) return;
    deferred = null;
    notify();
  }

  function init(): () => void {
    if (initialized || !win) return () => {};
    initialized = true;
    win.addEventListener('beforeinstallprompt', onBeforeInstallPrompt);
    win.addEventListener('appinstalled', onAppInstalled);
    return () => {
      if (!initialized) return;
      initialized = false;
      win.removeEventListener('beforeinstallprompt', onBeforeInstallPrompt);
      win.removeEventListener('appinstalled', onAppInstalled);
      deferred = null;
      notify();
    };
  }

  function canInstall(): boolean {
    return deferred !== null;
  }

  async function promptInstall(): Promise<InstallPromptResult> {
    const event = deferred;
    if (!event || prompting) return { outcome: 'unavailable' };
    prompting = true;
    try {
      await event.prompt();
      const choice = await event.userChoice;
      if (deferred === event) {
        deferred = null;
        notify();
      }
      const outcome: InstallOutcome =
        choice?.outcome === 'accepted' ? 'accepted' : 'dismissed';
      return { outcome, platform: choice?.platform };
    } catch {
      // Keep the captured event while the card shows the failure so the user can retry.
      return { outcome: 'unavailable' };
    } finally {
      prompting = false;
    }
  }

  function subscribe(listener: () => void): () => void {
    listeners.add(listener);
    return () => {
      listeners.delete(listener);
    };
  }

  return { init, canInstall, promptInstall, subscribe };
}

export const installPrompt = createInstallPromptController(defaultWindow());

/** Start listening for install events. Idempotent; returns a detach function. */
export function initInstallPrompt(): () => void {
  return installPrompt.init();
}

/** True when a captured beforeinstallprompt event can open the native install prompt. */
export function canInstall(): boolean {
  return installPrompt.canInstall();
}

/** Open the native install prompt and report the user's choice. */
export function promptInstall(): Promise<InstallPromptResult> {
  return installPrompt.promptInstall();
}

export function subscribeInstallPrompt(listener: () => void): () => void {
  return installPrompt.subscribe(listener);
}
