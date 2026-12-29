import { useEffect, useState } from 'react';
import { api, errorMessage } from '../api';
import {
  appUpdateStateAfterCheck,
  appUpdateStatusMessage,
  createUpdateReloader,
  extractVersionInfo,
  getWaitingServiceWorker,
  initialAppUpdateState,
  versionsMatch,
  watchServiceWorkerUpdates,
  type AppUpdateState,
} from '../appUpdate';
import { ErrorBlock } from './ui';

const CLIENT_VERSION = __APP_VERSION__;

/** Settings section: compare client/server versions, detect new releases, and apply waiting app updates. */
export function AppUpdatesCard() {
  const [state, setState] = useState<AppUpdateState>(() => initialAppUpdateState());
  const [error, setError] = useState<string | null>(null);
  const [applying, setApplying] = useState(false);
  const [reloader] = useState(() => createUpdateReloader());

  useEffect(() => {
    return watchServiceWorkerUpdates(
      () => {
        setError(null);
        setState((current) =>
          current.status === 'update-available' && current.waitingWorker
            ? current
            : { ...current, status: 'update-available', waitingWorker: true },
        );
      },
      {
        resolveInitialVersion: false,
        onControllerChange: () => {
          if (reloader.isReloadRequested()) reloader.reloadOnce();
        },
      },
    );
  }, [reloader]);

  async function handleCheck() {
    if (state.status === 'checking') return;
    setError(null);
    setState((current) => ({ ...current, status: 'checking' }));
    try {
      const [waiting, payload] = await Promise.all([
        getWaitingServiceWorker(),
        api.version({ refresh: true }),
      ]);
      const info = extractVersionInfo(payload);
      if (!info) {
        throw new Error('The server did not return a version.');
      }
      setState(
        appUpdateStateAfterCheck({
          clientVersion: CLIENT_VERSION,
          serverVersion: info.serverVersion,
          waitingWorker: Boolean(waiting),
          latestVersion: info.latestVersion,
          releaseUrl: info.releaseUrl,
          releaseCheckStatus: info.releaseCheckStatus,
          releaseCheckError: info.releaseCheckError,
          releaseUpdateAvailable: info.updateAvailable,
        }),
      );
    } catch (err) {
      setError(`Could not check for updates. ${errorMessage(err)}`);
      setState((current) => ({ ...current, status: 'error' }));
    }
  }

  async function handleApplyUpdate() {
    if (applying) return;
    setApplying(true);
    setError(null);
    const outcome = await reloader.requestActivation();
    if (outcome !== 'waiting') setApplying(false);
  }

  const checking = state.status === 'checking';
  const serverDiffers =
    state.serverVersion !== null && !versionsMatch(CLIENT_VERSION, state.serverVersion);
  const canApply = state.waitingWorker || serverDiffers;
  const hasNewRelease = Boolean(state.releaseUpdateAvailable && state.latestVersion);
  const statusMessage = appUpdateStatusMessage(state, CLIENT_VERSION);
  const serverVersion =
    state.serverVersion ?? (checking ? 'Checking…' : 'Not checked');
  const latestVersion = checking
    ? 'Checking…'
    : state.latestVersion
      ? state.latestVersion
      : state.releaseCheckStatus === 'unavailable'
        ? 'Unavailable'
        : state.releaseCheckStatus === 'disabled'
          ? 'Disabled'
          : 'Not checked';
  const updateLabel = state.waitingWorker ? 'Update now' : 'Reload';
  const applyLabel = applying
    ? state.waitingWorker
      ? 'Updating…'
      : 'Reloading…'
    : updateLabel;

  return (
    <section className="section app-updates-section" id="app-updates">
      <h2 className="serif" tabIndex={-1}>
        App updates
      </h2>
      <p className="section-intro muted">
        Check the version this browser is running, what the server reports, and whether a newer
        release is available.
      </p>

      <div className="app-updates-card">
        <dl className="app-updates-versions">
          <div className="app-updates-version">
            <dt>Client version</dt>
            <dd className="fig">{CLIENT_VERSION}</dd>
          </div>
          <div className="app-updates-version">
            <dt>Server version</dt>
            <dd className="fig">{serverVersion}</dd>
          </div>
          <div className="app-updates-version">
            <dt>Latest release</dt>
            <dd className="fig">{latestVersion}</dd>
          </div>
        </dl>

        <p className="app-updates-status" role="status" aria-live="polite">
          {statusMessage}
        </p>
        {error && <ErrorBlock message={error} onRetry={() => void handleCheck()} />}

        <div className="app-updates-actions">
          <button
            type="button"
            className="btn"
            onClick={() => void handleCheck()}
            disabled={checking || applying}
          >
            {checking ? 'Checking…' : 'Check for updates'}
          </button>
          {canApply && (
            <button
              type="button"
              className="btn-outline"
              onClick={() => void handleApplyUpdate()}
              disabled={applying}
            >
              {applyLabel}
            </button>
          )}
          {hasNewRelease && state.releaseUrl && (
            <a
              className="btn-outline app-updates-release-link"
              href={state.releaseUrl}
              target="_blank"
              rel="noopener noreferrer"
            >
              View release notes
            </a>
          )}
        </div>

        <p className="hint app-updates-host-note">
          Self-hosted or Docker server image updates happen on the host. Run{' '}
          <code>docker compose pull &amp;&amp; docker compose up -d</code>, then reload this
          page to load the updated web app. This page checks versions and reloads the browser
          app; it cannot pull or update the server container from the browser.
        </p>
      </div>
    </section>
  );
}
