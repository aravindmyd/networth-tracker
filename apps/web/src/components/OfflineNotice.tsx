import { useEffect, useState } from 'react';

/**
 * Small global notice when the browser is offline or API requests cannot reach the server.
 * Authenticated ledger data is never cached, so reads/writes still need a connection; this
 * keeps that limitation visible on cached shell screens and auth pages instead of appearing
 * as an unexplained failure.
 */
export function OfflineNotice() {
  const [offline, setOffline] = useState(
    () => typeof navigator !== 'undefined' && navigator.onLine === false,
  );

  useEffect(() => {
    const markOnline = () => setOffline(false);
    const markOffline = () => setOffline(true);
    window.addEventListener('online', markOnline);
    window.addEventListener('offline', markOffline);
    window.addEventListener('wt:network-ok', markOnline);
    window.addEventListener('wt:network-error', markOffline);
    setOffline(navigator.onLine === false);
    return () => {
      window.removeEventListener('online', markOnline);
      window.removeEventListener('offline', markOffline);
      window.removeEventListener('wt:network-ok', markOnline);
      window.removeEventListener('wt:network-error', markOffline);
    };
  }, []);

  if (!offline) return null;
  return (
    <div className="offline-banner" role="status" aria-live="polite">
      Offline or server unreachable — cached screens may be unavailable; changes need a
      connection.
    </div>
  );
}
