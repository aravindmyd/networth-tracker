import { useEffect, useRef, useState } from 'react';

interface UpdateMessage {
  type?: string;
}

/**
 * Tells the person when a newly deployed service worker is installed and waiting.
 * The new worker never activates on its own during an update; Reload asks it to skip
 * waiting and refreshes the page exactly once when the new worker takes control.
 */
export function UpdateBanner() {
  const [available, setAvailable] = useState(false);
  const [dismissed, setDismissed] = useState(false);
  const waitingWorkerRef = useRef<ServiceWorker | null>(null);
  const reloadRequestedRef = useRef(false);
  const reloadedRef = useRef(false);

  useEffect(() => {
    if (typeof navigator === 'undefined' || !('serviceWorker' in navigator)) return;
    const container = navigator.serviceWorker;
    if (!container) return;
    let cancelled = false;

    const showUpdate = (worker: ServiceWorker | null) => {
      waitingWorkerRef.current = worker;
      setAvailable(true);
    };

    void container
      .getRegistration()
      .then((registration) => {
        if (!cancelled && registration?.waiting) showUpdate(registration.waiting);
      })
      .catch(() => {
        // Registration lookup is best-effort; push messages still surface updates.
      });

    const onMessage = (event: MessageEvent) => {
      const data = event.data as UpdateMessage | null;
      if (!data || data.type !== 'SW_UPDATE_AVAILABLE') return;
      const source = event.source;
      showUpdate(
        typeof ServiceWorker !== 'undefined' && source instanceof ServiceWorker ? source : null,
      );
    };

    const onControllerChange = () => {
      if (!reloadRequestedRef.current || reloadedRef.current) return;
      reloadedRef.current = true;
      window.location.reload();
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
    let waiting = waitingWorkerRef.current;
    if ('serviceWorker' in navigator) {
      try {
        const registration = await navigator.serviceWorker.getRegistration();
        waiting = registration?.waiting ?? registration?.installing ?? waiting;
      } catch {
        // Fall back to the worker captured from the update message.
      }
    }
    if (waiting) {
      reloadRequestedRef.current = true;
      waiting.postMessage({ type: 'SKIP_WAITING' });
      return;
    }
    // No waiting worker (for example an update already applied): reload immediately.
    reloadRequestedRef.current = true;
    reloadedRef.current = true;
    window.location.reload();
  }

  if (!available || dismissed) return null;

  return (
    <div className="update-banner" role="status" aria-live="polite">
      <span className="update-banner-text">A new version is ready.</span>
      <div className="update-banner-actions">
        <button
          type="button"
          className="btn btn-sm"
          onClick={() => void handleReload()}
        >
          Reload
        </button>
        <button
          type="button"
          className="btn-quiet btn-sm"
          aria-label="Dismiss update notice"
          onClick={() => setDismissed(true)}
        >
          Dismiss
        </button>
      </div>
    </div>
  );
}
