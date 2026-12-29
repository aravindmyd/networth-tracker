/** Shared helpers for in-app version checks, service-worker updates and safe reloads. */

export const UPDATE_DISMISSED_VERSION_KEY = 'wt.updateDismissedVersion';
export const UPDATE_AVAILABLE_MESSAGE_TYPE = 'SW_UPDATE_AVAILABLE';
export const SW_VERSION_MESSAGE_TYPE = 'SW_VERSION';

export type AppUpdateStatus =
  | 'idle'
  | 'checking'
  | 'up-to-date'
  | 'update-available'
  | 'error';

export interface AppUpdateState {
  status: AppUpdateStatus;
  serverVersion: string | null;
  waitingWorker: boolean;
}

export interface ServiceWorkerRegistrationLike {
  waiting?: ServiceWorker | null;
  installing?: ServiceWorker | null;
}

export interface StorageLike {
  getItem(key: string): string | null;
  setItem(key: string, value: string): void;
  removeItem(key: string): void;
}

export interface ServiceWorkerUpdateEvent {
  worker: ServiceWorker | null;
  version: string | null;
  source: 'initial' | 'message';
}

export interface WatchServiceWorkerUpdatesOptions {
  /** Query GET_VERSION for an already waiting worker before notifying (default true). */
  resolveInitialVersion?: boolean;
  versionTimeoutMs?: number;
  onControllerChange?: () => void;
}

export interface VersionRequestOptions {
  timeoutMs?: number;
  signal?: AbortSignal;
}

export interface UpdateReloaderOptions {
  reload?: () => void;
  getRegistration?: () => Promise<ServiceWorkerRegistrationLike | null>;
  postSkipWaiting?: (worker: Pick<ServiceWorker, 'postMessage'>) => boolean;
}

export interface UpdateReloader {
  reloadOnce(): boolean;
  isReloadRequested(): boolean;
  requestActivation(): Promise<'waiting' | 'reloaded' | 'busy'>;
}

export type UpdateAvailability = 'up-to-date' | 'update-available';

export function normalizeVersion(value: string | null | undefined): string {
  return typeof value === 'string' ? value.trim() : '';
}

/** Read a non-empty version string from a version endpoint payload. */
export function extractServerVersion(payload: unknown): string | null {
  if (!payload || typeof payload !== 'object') return null;
  const version = (payload as { version?: unknown }).version;
  if (typeof version !== 'string') return null;
  const normalized = version.trim();
  return normalized.length > 0 ? normalized : null;
}

export function versionsMatch(clientVersion: string, serverVersion: string | null | undefined): boolean {
  const client = normalizeVersion(clientVersion);
  const server = normalizeVersion(serverVersion);
  return client.length > 0 && server.length > 0 && client === server;
}

/** A waiting service worker or a server/client version difference means an update is ready. */
export function resolveUpdateAvailability(input: {
  clientVersion: string;
  serverVersion?: string | null;
  waitingWorker?: boolean;
}): UpdateAvailability {
  if (input.waitingWorker) return 'update-available';
  return versionsMatch(input.clientVersion, input.serverVersion) ? 'up-to-date' : 'update-available';
}

export function initialAppUpdateState(waitingWorker = false): AppUpdateState {
  return waitingWorker
    ? { status: 'update-available', serverVersion: null, waitingWorker: true }
    : { status: 'idle', serverVersion: null, waitingWorker: false };
}

export function appUpdateStateAfterCheck(input: {
  clientVersion: string;
  serverVersion: string;
  waitingWorker?: boolean;
}): AppUpdateState {
  const serverVersion = normalizeVersion(input.serverVersion);
  const waitingWorker = Boolean(input.waitingWorker);
  return {
    status: resolveUpdateAvailability({
      clientVersion: input.clientVersion,
      serverVersion,
      waitingWorker,
    }),
    serverVersion: serverVersion || null,
    waitingWorker,
  };
}

export function appUpdateStatusMessage(state: AppUpdateState, clientVersion: string): string {
  if (state.status === 'checking') return 'Checking for updates…';
  if (state.status === 'up-to-date') return 'Wealth Tracker is up to date.';
  if (state.status !== 'update-available') return '';

  const serverDiffers =
    state.serverVersion !== null && !versionsMatch(clientVersion, state.serverVersion);
  if (serverDiffers && state.waitingWorker) {
    return `Update available. The server is running ${state.serverVersion}, this browser has ${clientVersion}, and a new app version is ready on this device.`;
  }
  if (serverDiffers) {
    return `Update available. The server is running ${state.serverVersion}, while this browser has ${clientVersion}.`;
  }
  return 'Update available. A new app version is ready on this device.';
}

function defaultSessionStorage(): StorageLike | null {
  try {
    return typeof window !== 'undefined' ? window.sessionStorage : null;
  } catch {
    return null;
  }
}

export function readDismissedUpdateVersion(
  storage: StorageLike | null = defaultSessionStorage(),
): string | null {
  if (!storage) return null;
  try {
    return storage.getItem(UPDATE_DISMISSED_VERSION_KEY);
  } catch {
    return null;
  }
}

export function writeDismissedUpdateVersion(
  version: string | null,
  storage: StorageLike | null = defaultSessionStorage(),
): void {
  if (!storage) return;
  try {
    if (version) storage.setItem(UPDATE_DISMISSED_VERSION_KEY, version);
    else storage.removeItem(UPDATE_DISMISSED_VERSION_KEY);
  } catch {
    // Session storage can be unavailable; dismissal still applies in memory.
  }
}

export function serviceWorkerContainer(): ServiceWorkerContainer | null {
  if (typeof navigator === 'undefined' || !('serviceWorker' in navigator)) return null;
  return navigator.serviceWorker ?? null;
}

export function getWaitingWorker(
  registration: ServiceWorkerRegistrationLike | null | undefined,
): ServiceWorker | null {
  return registration?.waiting ?? null;
}

export function getReloadableWorker(
  registration: ServiceWorkerRegistrationLike | null | undefined,
): ServiceWorker | null {
  return registration?.waiting ?? registration?.installing ?? null;
}

export async function getServiceWorkerRegistration(): Promise<ServiceWorkerRegistration | null> {
  const container = serviceWorkerContainer();
  if (!container) return null;
  try {
    return (await container.getRegistration()) ?? null;
  } catch {
    return null;
  }
}

export async function getWaitingServiceWorker(): Promise<ServiceWorker | null> {
  return getWaitingWorker(await getServiceWorkerRegistration());
}

/** Ask a service worker for its build version; resolves null on timeout or error. */
export function requestServiceWorkerVersion(
  worker: Pick<ServiceWorker, 'postMessage'>,
  options: VersionRequestOptions = {},
): Promise<string | null> {
  if (typeof MessageChannel === 'undefined') return Promise.resolve(null);
  const { timeoutMs = 1_000, signal } = options;
  if (signal?.aborted) return Promise.resolve(null);

  return new Promise((resolve) => {
    const channel = new MessageChannel();
    let settled = false;
    let timer: ReturnType<typeof setTimeout> | undefined;
    let onAbort = () => {};

    const finish = (version: string | null) => {
      if (settled) return;
      settled = true;
      if (timer !== undefined) clearTimeout(timer);
      signal?.removeEventListener('abort', onAbort);
      try {
        channel.port1.close();
      } catch {
        // Port may already be closed.
      }
      resolve(version);
    };

    onAbort = () => finish(null);

    channel.port1.onmessage = (event: MessageEvent<{ type?: string; version?: string }>) => {
      const data = event.data;
      if (!data || data.type !== SW_VERSION_MESSAGE_TYPE) return;
      finish(typeof data.version === 'string' && data.version.length > 0 ? data.version : null);
    };
    signal?.addEventListener('abort', onAbort, { once: true });
    timer = setTimeout(() => finish(null), timeoutMs);
    try {
      worker.postMessage({ type: 'GET_VERSION' }, [channel.port2]);
    } catch {
      finish(null);
    }
  });
}

export function postSkipWaitingMessage(
  worker: Pick<ServiceWorker, 'postMessage'>,
): boolean {
  try {
    worker.postMessage({ type: 'SKIP_WAITING' });
    return true;
  } catch {
    return false;
  }
}

/**
 * Watch for an already waiting worker and future SW_UPDATE_AVAILABLE messages.
 * Returns an unsubscribe/cleanup function.
 */
export function watchServiceWorkerUpdates(
  onUpdate: (event: ServiceWorkerUpdateEvent) => void,
  options: WatchServiceWorkerUpdatesOptions = {},
): () => void {
  const container = serviceWorkerContainer();
  if (!container) return () => {};

  let cancelled = false;
  const abortController = typeof AbortController === 'undefined' ? null : new AbortController();
  const resolveInitialVersion = options.resolveInitialVersion ?? true;

  void container
    .getRegistration()
    .then((registration) => {
      if (cancelled || !registration?.waiting) return;
      const waiting = registration.waiting;
      if (!resolveInitialVersion) {
        onUpdate({ worker: waiting, version: null, source: 'initial' });
        return;
      }
      void requestServiceWorkerVersion(waiting, {
        timeoutMs: options.versionTimeoutMs,
        signal: abortController?.signal,
      }).then((version) => {
        if (!cancelled) onUpdate({ worker: waiting, version, source: 'initial' });
      });
    })
    .catch(() => {
      // Registration lookup is best-effort; update messages still surface updates.
    });

  const onMessage = (event: MessageEvent) => {
    const data = event.data as { type?: string; version?: string } | null;
    if (!data || data.type !== UPDATE_AVAILABLE_MESSAGE_TYPE) return;
    const source = event.source;
    const worker =
      typeof ServiceWorker !== 'undefined' && source instanceof ServiceWorker ? source : null;
    onUpdate({
      worker,
      version: typeof data.version === 'string' ? data.version : null,
      source: 'message',
    });
  };

  const onControllerChange = () => options.onControllerChange?.();

  container.addEventListener('message', onMessage);
  container.addEventListener('controllerchange', onControllerChange);
  return () => {
    cancelled = true;
    abortController?.abort();
    container.removeEventListener('message', onMessage);
    container.removeEventListener('controllerchange', onControllerChange);
  };
}

let pageReloadRequested = false;

function defaultReloadPage(): void {
  if (pageReloadRequested) return;
  pageReloadRequested = true;
  if (typeof window !== 'undefined') window.location.reload();
}

/**
 * Owns the single-reload guard and waiting-worker activation for update actions.
 * Skips waiting when a waiting/installing worker exists; otherwise reloads immediately.
 * The default reload is shared across UpdateBanner and Settings so both never double-reload.
 */
export function createUpdateReloader(options: UpdateReloaderOptions = {}): UpdateReloader {
  const reload = options.reload ?? defaultReloadPage;
  const getRegistration = options.getRegistration ?? getServiceWorkerRegistration;
  const postSkipWaiting = options.postSkipWaiting ?? postSkipWaitingMessage;
  let reloaded = false;
  let requested = false;

  function reloadOnce(): boolean {
    if (reloaded) return false;
    reloaded = true;
    reload();
    return true;
  }

  async function requestActivation(): Promise<'waiting' | 'reloaded' | 'busy'> {
    if (requested || reloaded) return 'busy';
    requested = true;
    let registration: ServiceWorkerRegistrationLike | null = null;
    try {
      registration = await getRegistration();
    } catch {
      registration = null;
    }
    const waiting = getReloadableWorker(registration);
    if (!waiting) {
      requested = false;
      reloadOnce();
      return 'reloaded';
    }
    if (!postSkipWaiting(waiting)) {
      requested = false;
      reloadOnce();
      return 'reloaded';
    }
    return 'waiting';
  }

  return {
    reloadOnce,
    isReloadRequested: () => requested,
    requestActivation,
  };
}
