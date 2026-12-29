import test from 'node:test';
import assert from 'node:assert/strict';
import {
  UPDATE_DISMISSED_VERSION_KEY,
  appUpdateStateAfterCheck,
  appUpdateStatusMessage,
  compareSemver,
  createUpdateReloader,
  extractServerVersion,
  extractVersionInfo,
  getReloadableWorker,
  getWaitingWorker,
  initialAppUpdateState,
  isNewerVersion,
  postSkipWaitingMessage,
  readDismissedUpdateVersion,
  requestServiceWorkerVersion,
  resolveUpdateAvailability,
  versionsMatch,
  watchServiceWorkerUpdates,
  writeDismissedUpdateVersion,
} from '../src/appUpdate.ts';

function memoryStorage(initial = {}) {
  const data = new Map(Object.entries(initial));
  return {
    getItem(key) {
      return data.has(key) ? data.get(key) : null;
    },
    setItem(key, value) {
      data.set(key, String(value));
    },
    removeItem(key) {
      data.delete(key);
    },
  };
}

test('version comparison handles matches, differences, waiting workers and payloads', () => {
  assert.equal(versionsMatch('1.2.3', ' 1.2.3 '), true);
  assert.equal(versionsMatch('1.2.3', '1.2.4'), false);
  assert.equal(versionsMatch('', ''), false);
  assert.equal(isNewerVersion('1.17.10', 'v1.17.12'), true);
  assert.equal(isNewerVersion('1.17.10', '1.17.10'), false);
  assert.equal(isNewerVersion('1.17.12', 'v1.17.10'), false);
  assert.equal(isNewerVersion('1.17.10-rc.1', 'v1.17.10'), true);
  assert.equal(compareSemver('invalid', '1.0.0'), null);
  assert.equal(resolveUpdateAvailability({ clientVersion: '1.2.3', serverVersion: '1.2.3' }), 'up-to-date');
  assert.equal(resolveUpdateAvailability({ clientVersion: '1.2.3', serverVersion: '1.2.4' }), 'update-available');
  assert.equal(
    resolveUpdateAvailability({ clientVersion: '1.2.3', serverVersion: '1.2.3', waitingWorker: true }),
    'update-available',
  );
  assert.equal(
    resolveUpdateAvailability({
      clientVersion: '1.17.10',
      serverVersion: '1.17.10',
      releaseUpdateAvailable: true,
    }),
    'update-available',
  );
  assert.equal(extractServerVersion({ version: ' 1.2.3 ' }), '1.2.3');
  assert.equal(extractServerVersion({ version: '   ' }), null);
  assert.equal(extractServerVersion({ version: 123 }), null);
  assert.equal(extractServerVersion(null), null);

  assert.deepEqual(
    extractVersionInfo({
      version: '1.17.10',
      latest_version: 'v1.17.12',
      release_url: 'https://github.com/aravindmyd/networth-tracker/releases/tag/v1.17.12',
      update_available: true,
      release_check_status: 'ok',
      checked_at: '2026-12-29T17:00:00Z',
    }),
    {
      serverVersion: '1.17.10',
      latestVersion: '1.17.12',
      releaseUrl: 'https://github.com/aravindmyd/networth-tracker/releases/tag/v1.17.12',
      updateAvailable: true,
      releaseCheckStatus: 'ok',
      releaseCheckError: null,
      checkedAt: '2026-12-29T17:00:00Z',
    },
  );
  assert.equal(extractVersionInfo({ version: '1.17.10', release_url: 'javascript:alert(1)' })?.releaseUrl, null);
});

test('update state helpers resolve checked, waiting and message states', () => {
  assert.deepEqual(initialAppUpdateState(), {
    status: 'idle',
    serverVersion: null,
    waitingWorker: false,
  });
  assert.deepEqual(initialAppUpdateState(true), {
    status: 'update-available',
    serverVersion: null,
    waitingWorker: true,
  });

  const upToDate = appUpdateStateAfterCheck({
    clientVersion: '1.2.3',
    serverVersion: '1.2.3',
    waitingWorker: false,
  });
  assert.deepEqual(upToDate, {
    status: 'up-to-date',
    serverVersion: '1.2.3',
    waitingWorker: false,
  });
  assert.equal(appUpdateStatusMessage(upToDate, '1.2.3'), 'Wealth Tracker is up to date.');

  const serverDiffers = appUpdateStateAfterCheck({
    clientVersion: '1.2.3',
    serverVersion: '2.0.0',
    waitingWorker: false,
  });
  assert.deepEqual(serverDiffers, {
    status: 'update-available',
    serverVersion: '2.0.0',
    waitingWorker: false,
  });
  assert.match(appUpdateStatusMessage(serverDiffers, '1.2.3'), /Update available.*2\.0\.0.*1\.2\.3/);

  const waiting = appUpdateStateAfterCheck({
    clientVersion: '1.2.3',
    serverVersion: '1.2.3',
    waitingWorker: true,
  });
  assert.equal(waiting.status, 'update-available');
  assert.match(appUpdateStatusMessage(waiting, '1.2.3'), /new app version is ready on this device/i);
  assert.match(
    appUpdateStatusMessage({ ...waiting, serverVersion: '2.0.0' }, '1.2.3'),
    /server is running 2\.0\.0.*new app version is ready/i,
  );
  assert.equal(appUpdateStatusMessage({ ...waiting, status: 'checking' }, '1.2.3'), 'Checking for updates…');
  assert.equal(appUpdateStatusMessage({ ...waiting, status: 'error' }, '1.2.3'), '');
  assert.equal(appUpdateStatusMessage({ ...waiting, status: 'idle' }, '1.2.3'), '');

  const newerRelease = appUpdateStateAfterCheck({
    clientVersion: '1.17.10',
    serverVersion: '1.17.10',
    latestVersion: 'v1.17.12',
    releaseUrl: 'https://github.com/aravindmyd/networth-tracker/releases/tag/v1.17.12',
    releaseCheckStatus: 'ok',
    releaseUpdateAvailable: true,
  });
  assert.equal(newerRelease.status, 'update-available');
  assert.equal(newerRelease.latestVersion, '1.17.12');
  assert.match(
    appUpdateStatusMessage(newerRelease, '1.17.10'),
    /New release available: 1\.17\.12.*1\.17\.10/,
  );

  const unavailable = appUpdateStateAfterCheck({
    clientVersion: '1.17.10',
    serverVersion: '1.17.10',
    releaseCheckStatus: 'unavailable',
    releaseCheckError: 'Release check rate-limited.',
  });
  assert.equal(unavailable.status, 'up-to-date');
  assert.match(
    appUpdateStatusMessage(unavailable, '1.17.10'),
    /latest release check is unavailable.*rate-limited/i,
  );
});

test('dismissed update versions persist per tab storage and tolerate unavailable storage', () => {
  const storage = memoryStorage();
  assert.equal(readDismissedUpdateVersion(storage), null);
  writeDismissedUpdateVersion('cache-v2', storage);
  assert.equal(storage.getItem(UPDATE_DISMISSED_VERSION_KEY), 'cache-v2');
  assert.equal(readDismissedUpdateVersion(storage), 'cache-v2');
  writeDismissedUpdateVersion(null, storage);
  assert.equal(storage.getItem(UPDATE_DISMISSED_VERSION_KEY), null);
  assert.equal(readDismissedUpdateVersion(null), null);
  writeDismissedUpdateVersion('cache-v3', null);
});

test('waiting worker helpers pick waiting before installing and skip installing for waiting-only checks', () => {
  const waiting = { postMessage() {} };
  const installing = { postMessage() {} };
  assert.equal(getWaitingWorker({ waiting, installing }), waiting);
  assert.equal(getWaitingWorker({ installing }), null);
  assert.equal(getWaitingWorker(null), null);
  assert.equal(getReloadableWorker({ waiting, installing }), waiting);
  assert.equal(getReloadableWorker({ installing }), installing);
  assert.equal(getReloadableWorker(null), null);
});

test('requestServiceWorkerVersion resolves SW_VERSION replies and times out or aborts to null', async () => {
  const replyingWorker = {
    postMessage(message, ports) {
      assert.deepEqual(message, { type: 'GET_VERSION' });
      ports[0].postMessage({ type: 'SW_VERSION', version: 'build-123' });
    },
  };
  assert.equal(await requestServiceWorkerVersion(replyingWorker, { timeoutMs: 200 }), 'build-123');

  const silentWorker = { postMessage() {} };
  assert.equal(await requestServiceWorkerVersion(silentWorker, { timeoutMs: 20 }), null);

  const controller = new AbortController();
  const pending = requestServiceWorkerVersion(silentWorker, {
    timeoutMs: 5_000,
    signal: controller.signal,
  });
  controller.abort();
  assert.equal(await pending, null);

  const thrownWorker = {
    postMessage() {
      throw new Error('worker gone');
    },
  };
  assert.equal(await requestServiceWorkerVersion(thrownWorker, { timeoutMs: 50 }), null);
});

test('postSkipWaitingMessage posts SKIP_WAITING and reports failures', () => {
  const sent = [];
  assert.equal(postSkipWaitingMessage({ postMessage: (message) => sent.push(message) }), true);
  assert.deepEqual(sent, [{ type: 'SKIP_WAITING' }]);
  assert.equal(
    postSkipWaitingMessage({
      postMessage() {
        throw new Error('gone');
      },
    }),
    false,
  );
});

test('watchServiceWorkerUpdates detects waiting workers and update messages, then cleans up', async () => {
  const listeners = new Map();
  const container = {
    addEventListener(type, listener) {
      if (!listeners.has(type)) listeners.set(type, new Set());
      listeners.get(type).add(listener);
    },
    removeEventListener(type, listener) {
      listeners.get(type)?.delete(listener);
    },
    async getRegistration() {
      return { waiting: { postMessage() {} } };
    },
  };
  const originalNavigator = Object.getOwnPropertyDescriptor(globalThis, 'navigator');
  Object.defineProperty(globalThis, 'navigator', {
    configurable: true,
    value: { serviceWorker: container },
  });
  try {
    const events = [];
    let controllerChanges = 0;
    const stop = watchServiceWorkerUpdates(
      (event) => events.push(event),
      {
        resolveInitialVersion: false,
        onControllerChange: () => {
          controllerChanges += 1;
        },
      },
    );
    await new Promise((resolve) => setTimeout(resolve, 0));
    assert.equal(events.length, 1);
    assert.equal(events[0].source, 'initial');
    assert.equal(events[0].version, null);
    assert.ok(events[0].worker);

    const message = {
      data: { type: 'SW_UPDATE_AVAILABLE', version: 'build-2' },
      source: null,
    };
    for (const listener of listeners.get('message') ?? []) listener(message);
    assert.equal(events.length, 2);
    assert.equal(events[1].source, 'message');
    assert.equal(events[1].version, 'build-2');

    // Unrelated messages are ignored.
    for (const listener of listeners.get('message') ?? []) {
      listener({ data: { type: 'OTHER' }, source: null });
    }
    assert.equal(events.length, 2);

    for (const listener of listeners.get('controllerchange') ?? []) listener();
    assert.equal(controllerChanges, 1);

    stop();
    assert.equal(listeners.get('message')?.size ?? 0, 0);
    assert.equal(listeners.get('controllerchange')?.size ?? 0, 0);
  } finally {
    if (originalNavigator) Object.defineProperty(globalThis, 'navigator', originalNavigator);
    else delete globalThis.navigator;
  }
});

test('createUpdateReloader skips waiting, reloads once and falls back without a waiting worker', async () => {
  let reloads = 0;
  const reload = () => {
    reloads += 1;
  };

  const immediate = createUpdateReloader({
    reload,
    getRegistration: async () => null,
  });
  assert.equal(await immediate.requestActivation(), 'reloaded');
  assert.equal(reloads, 1);
  assert.equal(immediate.reloadOnce(), false);
  assert.equal(await immediate.requestActivation(), 'busy');
  assert.equal(reloads, 1);

  reloads = 0;
  const skipped = [];
  const waitingWorker = { postMessage: (message) => skipped.push(message) };
  const waiting = createUpdateReloader({
    reload,
    getRegistration: async () => ({ waiting: waitingWorker }),
    postSkipWaiting: (worker) => {
      worker.postMessage({ type: 'SKIP_WAITING' });
      return true;
    },
  });
  assert.equal(await waiting.requestActivation(), 'waiting');
  assert.equal(waiting.isReloadRequested(), true);
  assert.deepEqual(skipped, [{ type: 'SKIP_WAITING' }]);
  assert.equal(reloads, 0);
  assert.equal(await waiting.requestActivation(), 'busy');
  assert.equal(waiting.reloadOnce(), true);
  assert.equal(waiting.reloadOnce(), false);
  assert.equal(reloads, 1);

  reloads = 0;
  const postFails = createUpdateReloader({
    reload,
    getRegistration: async () => ({ installing: { postMessage() {} } }),
    postSkipWaiting: () => false,
  });
  assert.equal(await postFails.requestActivation(), 'reloaded');
  assert.equal(reloads, 1);
  assert.equal(postFails.isReloadRequested(), false);

  reloads = 0;
  const lookupFails = createUpdateReloader({
    reload,
    getRegistration: async () => {
      throw new Error('registration error');
    },
  });
  assert.equal(await lookupFails.requestActivation(), 'reloaded');
  assert.equal(reloads, 1);
});

test('default reload guard prevents UpdateBanner and Settings reloading the page twice', async () => {
  let reloads = 0;
  const originalWindow = Object.getOwnPropertyDescriptor(globalThis, 'window');
  Object.defineProperty(globalThis, 'window', {
    configurable: true,
    value: {
      location: {
        reload() {
          reloads += 1;
        },
      },
    },
  });
  try {
    const banner = createUpdateReloader({ getRegistration: async () => null });
    const settings = createUpdateReloader({ getRegistration: async () => null });
    assert.equal(await banner.requestActivation(), 'reloaded');
    assert.equal(await settings.requestActivation(), 'reloaded');
    assert.equal(reloads, 1);
  } finally {
    if (originalWindow) Object.defineProperty(globalThis, 'window', originalWindow);
    else delete globalThis.window;
  }
});
