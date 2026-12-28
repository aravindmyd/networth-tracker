import { useEffect, useState, useSyncExternalStore } from 'react';
import {
  canInstall,
  dismissInstall,
  initInstallPrompt,
  isIOS,
  isInstallDismissed,
  isStandalone,
  promptInstall,
  subscribeInstallPrompt,
} from '../installPrompt';
import { IconDownload } from './icons';
import { Sheet } from './ui';

/** Settings card for installing the PWA; hidden when installed, dismissed or unsupported. */
export function InstallAppCard({
  id,
  onDismiss,
}: {
  id?: string;
  onDismiss?: () => void;
} = {}) {
  useEffect(() => initInstallPrompt(), []);
  const nativeInstallable = useSyncExternalStore(
    subscribeInstallPrompt,
    canInstall,
    () => false,
  );
  const [dismissed, setDismissed] = useState(() => isInstallDismissed());
  const [sheetOpen, setSheetOpen] = useState(false);
  const [busy, setBusy] = useState(false);
  const [notice, setNotice] = useState<string | null>(null);

  if (isStandalone() || dismissed) return null;
  const mode = nativeInstallable ? 'native' : isIOS() ? 'ios' : null;
  if (!mode) return null;

  async function handleInstall() {
    if (busy) return;
    setBusy(true);
    setNotice(null);
    try {
      const result = await promptInstall();
      if (result.outcome === 'unavailable') {
        setNotice('Install prompt is not available right now. Use your browser menu to install.');
      }
    } finally {
      setBusy(false);
    }
  }

  function handleDismiss() {
    dismissInstall();
    setDismissed(true);
    onDismiss?.();
  }

  return (
    <>
      <section
        id={id}
        className="settings-group install-group"
        aria-labelledby="settings-group-app"
      >
        <div className="settings-group-head">
          <h2 id="settings-group-app" className="settings-group-title">
            App
          </h2>
          <p className="settings-group-desc">
            Install Wealth Tracker on this device for quick access.
          </p>
        </div>
        <div className="settings-card-grid">
          <div className="settings-card install-card">
            <span className="settings-card-top">
              <span className="settings-card-icon" aria-hidden="true">
                <IconDownload size={19} />
              </span>
              <span className="settings-card-title">Install app</span>
            </span>
            <span className="settings-card-summary">
              {mode === 'ios'
                ? 'Add Wealth Tracker to your Home Screen for quick, full-screen access from your browser.'
                : 'Add Wealth Tracker to this device for quick, full-screen access.'}
            </span>
            <div className="install-card-actions">
              <button
                type="button"
                className="btn install-card-button"
                onClick={mode === 'native' ? handleInstall : () => setSheetOpen(true)}
                disabled={busy}
              >
                {mode === 'native'
                  ? busy
                    ? 'Opening install prompt…'
                    : 'Install app'
                  : 'Show install steps'}
              </button>
              <button type="button" className="lnk-btn install-dismiss" onClick={handleDismiss}>
                Not now
              </button>
            </div>
            {notice && (
              <span className="install-card-notice" role="status">
                {notice}
              </span>
            )}
          </div>
        </div>
      </section>
      {mode === 'ios' && (
        <Sheet open={sheetOpen} title="Install Wealth Tracker" onClose={() => setSheetOpen(false)}>
          <p className="install-sheet-intro">
            Your browser cannot install from a button. Add the app to your Home Screen:
          </p>
          <ol className="install-steps">
            <li>Tap the Share button in your browser toolbar.</li>
            <li>
              Scroll down and tap <strong>Add to Home Screen</strong>.
            </li>
            <li>
              Tap <strong>Add</strong> to finish.
            </li>
          </ol>
          <p className="sheet-note muted">
            Share → Add to Home Screen. Open the new icon to use Wealth Tracker full screen.
          </p>
        </Sheet>
      )}
    </>
  );
}
