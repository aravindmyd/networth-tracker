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

export type ReleaseCheckStatus = 'ok' | 'disabled' | 'unavailable';

export interface VersionPayloadInfo {
  serverVersion: string;
  latestVersion: string | null;
  releaseUrl: string | null;
  updateAvailable: boolean;
  releaseCheckStatus: ReleaseCheckStatus | null;
  releaseCheckError: string | null;
  checkedAt: string | null;
}

export interface AppUpdateState {
  status: AppUpdateStatus;
  serverVersion: string | null;
  waitingWorker: boolean;
  latestVersion?: string | null;
  releaseUrl?: string | null;
  releaseCheckStatus?: ReleaseCheckStatus | null;
  releaseCheckError?: string | null;
  releaseUpdateAvailable?: boolean;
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

const SEMVER_RE =
  /^[vV]?(0|[1-9]\d*)\.(0|[1-9]\d*)\.(0|[1-9]\d*)(?:-([0-9A-Za-z-]+(?:\.[0-9A-Za-z-]+)*))?(?:\+[0-9A-Za-z-]+(?:\.[0-9A-Za-z-]+)*)?$/;

export function normalizeVersion(value: string | null | undefined): string {
  return typeof value === 'string' ? value.trim() : '';
}

export function stripVersionPrefix(value: string | null | undefined): string {
  const normalized = normalizeVersion(value);
  if (normalized.length >= 2 && (normalized[0] === 'v' || normalized[0] === 'V') && /^\d/.test(normalized[1])) {
    return normalized.slice(1);
  }
  return normalized;
}

interface ParsedSemver {
  major: number;
  minor: number;
  patch: number;
  prerelease: string[];
}

export function parseSemver(value: string | null | undefined): ParsedSemver | null {
  const raw = normalizeVersion(value);
  if (!raw) return null;
  const match = SEMVER_RE.exec(raw);
  if (!match) return null;
  return {
    major: Number(match[1]),
    minor: Number(match[2]),
    patch: Number(match[3]),
    prerelease: match[4] ? match[4].split('.') : [],
  };
}

function comparePrerelease(left: string[], right: string[]): number {
  if (left.length === 0 && right.length === 0) return 0;
  if (left.length === 0) return 1;
  if (right.length === 0) return -1;
  const count = Math.min(left.length, right.length);
  for (let i = 0; i < count; i += 1) {
    const l = left[i];
    const r = right[i];
    if (l === r) continue;
    const lNum = /^\d+$/.test(l);
    const rNum = /^\d+$/.test(r);
    if (lNum && rNum) return Number(l) < Number(r) ? -1 : 1;
    if (lNum) return -1;
    if (rNum) return 1;
    return l < r ? -1 : 1;
  }
  if (left.length === right.length) return 0;
  return left.length < right.length ? -1 : 1;
}

export function compareSemver(
  left: string | null | undefined,
  right: string | null | undefined,
): number | null {
  const a = parseSemver(left);
  const b = parseSemver(right);
  if (!a || !b) return null;
  if (a.major !== b.major) return a.major < b.major ? -1 : 1;
  if (a.minor !== b.minor) return a.minor < b.minor ? -1 : 1;
  if (a.patch !== b.patch) return a.patch < b.patch ? -1 : 1;
  return comparePrerelease(a.prerelease, b.prerelease);
}

export function isNewerVersion(
  current: string | null | undefined,
  candidate: string | null | undefined,
): boolean {
  return compareSemver(current, candidate) === -1;
}

function safeReleaseUrl(raw: unknown): string | null {
  if (typeof raw !== 'string') return null;
  const trimmed = raw.trim();
  if (!trimmed || /[\s\x00-\x1f]/.test(trimmed)) return null;
  try {
    const parsed = new URL(trimmed);
    if (parsed.protocol !== 'https:' && parsed.protocol !== 'http:') return null;
    return trimmed;
  } catch {
    return null;
  }
}

/** Read a non-empty version string from a version endpoint payload. */
export function extractServerVersion(payload: unknown): string | null {
  if (!payload || typeof payload !== 'object') return null;
  const version = (payload as { version?: unknown }).version;
  if (typeof version !== 'string') return null;
  const normalized = version.trim();
  return normalized.length > 0 ? normalized : null;
}

/** Extract server version and optional latest-release metadata from GET /api/v1/version. */
export function extractVersionInfo(payload: unknown): VersionPayloadInfo | null {
  const serverVersion = extractServerVersion(payload);
  if (!serverVersion) return null;
  const record = payload as Record<string, unknown>;
  const rawLatest = typeof record.latest_version === 'string' ? stripVersionPrefix(record.latest_version) : '';
  const latestVersion = rawLatest.length > 0 ? rawLatest : null;
  const rawStatus = record.release_check_status;
  const releaseCheckStatus: ReleaseCheckStatus | null =
    rawStatus === 'ok' || rawStatus === 'disabled' || rawStatus === 'unavailable' ? rawStatus : null;
  const releaseCheckError =
    typeof record.release_check_error === 'string' && record.release_check_error.trim().length > 0
      ? record.release_check_error.trim()
      : null;
  const checkedAt =
    typeof record.checked_at === 'string' && record.checked_at.trim().length > 0
      ? record.checked_at.trim()
      : null;
  const updateAvailable =
    record.update_available === true ||
    (latestVersion !== null && isNewerVersion(serverVersion, latestVersion));

  return {
    serverVersion,
    latestVersion,
    releaseUrl: safeReleaseUrl(record.release_url),
    updateAvailable,
    releaseCheckStatus,
    releaseCheckError,
    checkedAt,
  };
}

export function versionsMatch(clientVersion: string, serverVersion: string | null | undefined): boolean {
  const client = normalizeVersion(clientVersion);
  const server = normalizeVersion(serverVersion);
  return client.length > 0 && server.length > 0 && client === server;
}

/** A waiting service worker, client/server mismatch, or newer release means an update is available. */
export function resolveUpdateAvailability(input: {
  clientVersion: string;
  serverVersion?: string | null;
  waitingWorker?: boolean;
  releaseUpdateAvailable?: boolean;
}): UpdateAvailability {
  if (input.waitingWorker || input.releaseUpdateAvailable) return 'update-available';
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
  latestVersion?: string | null;
  releaseUrl?: string | null;
  releaseCheckStatus?: ReleaseCheckStatus | null;
  releaseCheckError?: string | null;
  releaseUpdateAvailable?: boolean;
}): AppUpdateState {
  const serverVersion = normalizeVersion(input.serverVersion);
  const waitingWorker = Boolean(input.waitingWorker);
  const latestVersion = input.latestVersion ? stripVersionPrefix(input.latestVersion) : null;
  const releaseUpdateAvailable = Boolean(
    input.releaseUpdateAvailable ||
      (latestVersion && serverVersion && isNewerVersion(serverVersion, latestVersion)),
  );
  return {
    status: resolveUpdateAvailability({
      clientVersion: input.clientVersion,
      serverVersion,
      waitingWorker,
      releaseUpdateAvailable,
    }),
    serverVersion: serverVersion || null,
    waitingWorker,
    ...(latestVersion !== null ? { latestVersion } : {}),
    ...(input.releaseUrl ? { releaseUrl: input.releaseUrl } : {}),
    ...(input.releaseCheckStatus ? { releaseCheckStatus: input.releaseCheckStatus } : {}),
    ...(input.releaseCheckError ? { releaseCheckError: input.releaseCheckError } : {}),
    ...(releaseUpdateAvailable ? { releaseUpdateAvailable: true } : {}),
  };
}

export function appUpdateStatusMessage(state: AppUpdateState, clientVersion: string): string {
  if (state.status === 'checking') return 'Checking for updates…';
  if (state.status === 'up-to-date') {
    if (state.releaseCheckStatus === 'unavailable') {
      const reason = state.releaseCheckError ? ` ${state.releaseCheckError}` : '';
      return `This browser matches the server, but the latest release check is unavailable.${reason}`;
    }
    return 'Wealth Tracker is up to date.';
  }
  if (state.status !== 'update-available') return '';

  const serverDiffers =
    state.serverVersion !== null && !versionsMatch(clientVersion, state.serverVersion);
  const hasNewRelease = Boolean(state.releaseUpdateAvailable && state.latestVersion);

  if (hasNewRelease && serverDiffers) {
    return `Update available. Version ${state.latestVersion} is released (server is ${state.serverVersion}, browser is ${clientVersion}).`;
  }
  if (hasNewRelease && state.waitingWorker) {
    return `Update available. Version ${state.latestVersion} is released (server is ${state.serverVersion}), and a new app version is ready on this device.`;
  }
  if (hasNewRelease) {
    return `New release available: ${state.latestVersion} (server is running ${state.serverVersion}). Update the server container on the host to upgrade.`;
  }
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
