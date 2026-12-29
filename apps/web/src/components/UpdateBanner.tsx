import { useEffect, useRef, useState } from 'react';
import {
  createUpdateReloader,
  readDismissedUpdateVersion,
  watchServiceWorkerUpdates,
  writeDismissedUpdateVersion,
} from '../appUpdate';

interface PendingUpdate {
  version: string | null;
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
    readDismissedUpdateVersion(),
  );
  const [reloader] = useState(() => createUpdateReloader());
  const dismissedVersionRef = useRef<string | null>(dismissedVersion);
  const bannerOpenRef = useRef(false);

  useEffect(() => {
    const showUpdate = (version: string | null) => {
      let dismissed = dismissedVersionRef.current;
      if (version && dismissed && dismissed !== version) {
        dismissed = null;
        dismissedVersionRef.current = null;
        writeDismissedUpdateVersion(null);
        setDismissedVersion(null);
      }
      bannerOpenRef.current = !(version && dismissed === version);
      setPending({ version });
    };

    return watchServiceWorkerUpdates(
      (event) => showUpdate(event.version),
      {
        onControllerChange: () => {
          const wasBannerOpen = bannerOpenRef.current;
          bannerOpenRef.current = false;
          setPending(null);
          if (reloader.isReloadRequested() || wasBannerOpen) reloader.reloadOnce();
        },
      },
    );
  }, [reloader]);

  async function handleReload() {
    await reloader.requestActivation();
  }

  function dismiss() {
    const version = pending?.version ?? null;
    dismissedVersionRef.current = version;
    if (version) {
      writeDismissedUpdateVersion(version);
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
