import { useEffect, useRef, useState } from 'react';

const DISMISSED_VERSION_KEY = 'wt.updateDismissedVersion';

interface UpdateMessage {
  type?: string;
  version?: string;
}

interface VersionReply {
  type?: string;
  version?: string;
}

interface PendingUpdate {
  version: string | null;
}

function readDismissedVersion(): string | null {
  try {
    return window.sessionStorage.getItem(DISMISSED_VERSION_KEY);
  } catch {
    return null;
  }
}

function writeDismissedVersion(version: string | null): void {
  try {
    if (version) window.sessionStorage.setItem(DISMISSED_VERSION_KEY, version);
    else window.sessionStorage.removeItem(DISMISSED_VERSION_KEY);
  } catch {
    // Session storage can be unavailable; dismissal still applies in memory.
  }
}

/**
 * Tells the person when a newly deployed service worker is installed and waiting.
 * The new worker never activates on its own during an update; Reload asks a worker that is
 * actually waiting/installing to skip waiting and refreshes the page exactly once when the
 * new worker takes control. A dismissal is remembered per worker version for this tab.
 */
export function UpdateBanner() {
  const [pending, setPending] = useState<PendingUpdate | null>(null);
  const [dismissedVersion, setDismissedVersion] = useState<string | null>(() =>
    readDismissedVersion(),
  );
  const dismissedVersionRef = useRef<string | null>(dismissedVersion);
  const waitingWorkerRef = useRef<ServiceWorker | null>(null);
  const bannerOpenRef = useRef(false);
  const reloadRequestedRef = useRef(false);
  const reloadedRef = useRef(false);

  function reloadOnce() {
    if (reloadedRef.current) return;
    reloadedRef.current = true;
    window.location.reload();
  }

  useEffect(() => {
    if (typeof navigator === 'undefined' || !('serviceWorker' in navigator)) return;
    const container = navigator.serviceWorker;
    if (!container) return;
    let cancelled = false;

    const showUpdate = (worker: ServiceWorker | null, version: string | null) => {
      let dismissed = dismissedVersionRef.current;
      if (version && dismissed && dismissed !== version) {
        dismissed = null;
        dismissedVersionRef.current = null;
        writeDismissedVersion(null);
        setDismissedVersion(null);
      }
      waitingWorkerRef.current = worker;
      bannerOpenRef.current = !(version && dismissed === version);
      setPending({ version });
    };

    const requestWaitingVersion = (worker: ServiceWorker) => {
      if (typeof MessageChannel === 'undefined') {
        showUpdate(worker, null);
        return;
      }
      const channel = new MessageChannel();
      let settled = false;
      let timer = 0;
      const finish = (version: string | null) => {
        if (settled || cancelled) return;
        settled = true;
        window.clearTimeout(timer);
        channel.port1.close();
        showUpdate(worker, version);
      };
      channel.port1.onmessage = (event: MessageEvent<VersionReply>) => {
        const data = event.data;
        if (!data || data.type !== 'SW_VERSION') return;
        finish(typeof data.version === 'string' && data.version ? data.version : null);
      };
      timer = window.setTimeout(() => finish(null), 1_000);
      try {
        worker.postMessage({ type: 'GET_VERSION' }, [channel.port2]);
      } catch {
        finish(null);
      }
    };

    void container
      .getRegistration()
      .then((registration) => {
        if (cancelled || !registration?.waiting) return;
        requestWaitingVersion(registration.waiting);
      })
      .catch(() => {
        // Registration lookup is best-effort; push messages still surface updates.
      });

    const onMessage = (event: MessageEvent) => {
      const data = event.data as UpdateMessage | null;
      if (!data || data.type !== 'SW_UPDATE_AVAILABLE') return;
      const source = event.source;
      const worker =
        typeof ServiceWorker !== 'undefined' && source instanceof ServiceWorker ? source : null;
      showUpdate(worker, typeof data.version === 'string' ? data.version : null);
    };

    const onControllerChange = () => {
      const wasBannerOpen = bannerOpenRef.current;
      waitingWorkerRef.current = null;
      bannerOpenRef.current = false;
      setPending(null);
      if (reloadRequestedRef.current || wasBannerOpen) reloadOnce();
    };

    container.addEventListener('message', onMessage);
    container.addEventListener('controllerchange', onControllerChange);
    return () => {
      cancelled = true;
      container.removeEventListener('message', onMessage);
      container.removeEventListener('controllerchange', onControllerChange);
    };
  }, []);

  async function handleReload() {
    if (reloadRequestedRef.current) return;
    reloadRequestedRef.current = true;
    let waiting: ServiceWorker | null = null;
    try {
      if ('serviceWorker' in navigator) {
        const registration = await navigator.serviceWorker.getRegistration();
        waiting = registration?.waiting ?? registration?.installing ?? null;
      }
    } catch {
      waiting = null;
    }
    if (reloadedRef.current) return;
    if (!waiting) {
      reloadRequestedRef.current = false;
      reloadOnce();
      return;
    }
    waitingWorkerRef.current = waiting;
    try {
      waiting.postMessage({ type: 'SKIP_WAITING' });
    } catch {
      reloadRequestedRef.current = false;
      waitingWorkerRef.current = null;
      reloadOnce();
    }
  }

  function dismiss() {
    const version = pending?.version ?? null;
    dismissedVersionRef.current = version;
    if (version) {
      writeDismissedVersion(version);
      setDismissedVersion(version);
    }
    bannerOpenRef.current = false;
    setPending(null);
  }

  if (!pending) return null;
  if (pending.version && dismissedVersion === pending.version) return null;

  return (
    <div className="update-banner">
      <span className="update-banner-text" role="status" aria-live="polite">
        A new version is ready.
      </span>
      <div className="update-banner-actions">
        <button type="button" className="btn btn-sm" onClick={() => void handleReload()}>
          Reload
        </button>
        <button
          type="button"
          className="btn-quiet btn-sm"
          aria-label="Dismiss update notice"
          onClick={dismiss}
        >
          Dismiss
        </button>
      </div>
    </div>
  );
}
