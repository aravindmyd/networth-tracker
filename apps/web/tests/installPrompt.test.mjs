import test from 'node:test';
import assert from 'node:assert/strict';
import {
  INSTALL_DISMISS_KEY,
  INSTALL_DISMISS_MS,
  createInstallPromptController,
  dismissInstall,
  isInstallDismissed,
  isIOS,
  isStandalone,
} from '../src/installPrompt.ts';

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
    has(key) {
      return data.has(key);
    },
  };
}

function matchMediaReturning(matches, seen) {
  return (query) => {
    seen.push(query);
    return { matches };
  };
}

function fakePromptEvent(outcome, options = {}) {
  return {
    defaultPrevented: false,
    promptCalls: 0,
    preventDefault() {
      this.defaultPrevented = true;
    },
    async prompt() {
      this.promptCalls += 1;
      if (options.promptError) throw new Error('prompt failed');
    },
    get userChoice() {
      if (options.choiceError) return Promise.reject(new Error('choice failed'));
      return Promise.resolve({ outcome, platform: options.platform ?? 'web' });
    },
  };
}

function createFakeWindow() {
  const listeners = new Map();
  return {
    addEventListener(type, listener) {
      if (!listeners.has(type)) listeners.set(type, new Set());
      listeners.get(type).add(listener);
    },
    removeEventListener(type, listener) {
      listeners.get(type)?.delete(listener);
    },
    dispatch(type, event) {
      for (const listener of [...(listeners.get(type) ?? [])]) listener(event);
    },
    listenerCount(type) {
      return listeners.get(type)?.size ?? 0;
    },
  };
}

test('isStandalone detects standalone display mode and navigator.standalone', () => {
  const queries = [];
  assert.equal(
    isStandalone({ navigator: {}, matchMedia: matchMediaReturning(true, queries) }),
    true,
  );
  assert.deepEqual(queries, ['(display-mode: standalone)']);

  assert.equal(
    isStandalone({ navigator: {}, matchMedia: matchMediaReturning(false, []) }),
    false,
  );
  assert.equal(
    isStandalone({
      navigator: { standalone: true },
      matchMedia: matchMediaReturning(false, []),
    }),
    true,
  );
  assert.equal(
    isStandalone({ navigator: { standalone: false }, matchMedia: null }),
    false,
  );
  assert.equal(isStandalone({ navigator: null, matchMedia: null }), false);
  assert.equal(
    isStandalone({
      navigator: {},
      matchMedia: () => {
        throw new Error('matchMedia unavailable');
      },
    }),
    false,
  );
});

test('isIOS detects iPhone, iPad, iPod and iPadOS desktop-mode user agents', () => {
  const iphone =
    'Mozilla/5.0 (iPhone; CPU iPhone OS 17_5 like Mac OS X) AppleWebKit/605.1.15 (KHTML, like Gecko) Version/17.5 Mobile/15E148 Safari/604.1';
  const ipad =
    'Mozilla/5.0 (iPad; CPU OS 16_6 like Mac OS X) AppleWebKit/605.1.15 (KHTML, like Gecko) Version/16.6 Mobile/15E148 Safari/604.1';
  const android =
    'Mozilla/5.0 (Linux; Android 14; Pixel 8) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/126.0.0.0 Mobile Safari/537.36';

  assert.equal(isIOS({ navigator: { userAgent: iphone } }), true);
  assert.equal(isIOS({ navigator: { userAgent: ipad } }), true);
  assert.equal(
    isIOS({
      navigator: { userAgent: 'Mozilla/5.0 (iPod touch; CPU iPhone OS 15_0 like Mac OS X)' },
    }),
    true,
  );
  assert.equal(
    isIOS({ navigator: { userAgent: 'Macintosh', platform: 'MacIntel', maxTouchPoints: 5 } }),
    true,
  );
  assert.equal(
    isIOS({ navigator: { userAgent: 'Macintosh', platform: 'MacIntel', maxTouchPoints: 0 } }),
    false,
  );
  assert.equal(isIOS({ navigator: { userAgent: android } }), false);
  assert.equal(isIOS({ navigator: { userAgent: '' } }), false);
  assert.equal(isIOS({ navigator: null }), false);
});

test('dismissal is remembered for 30 days in the injected storage', () => {
  const storage = memoryStorage();
  const now = 1_700_000_000_000;

  assert.equal(isInstallDismissed(storage, now), false);
  dismissInstall(storage, now);
  assert.equal(storage.getItem(INSTALL_DISMISS_KEY), String(now));
  assert.equal(isInstallDismissed(storage, now), true);
  assert.equal(isInstallDismissed(storage, now + INSTALL_DISMISS_MS - 1), true);
  assert.equal(isInstallDismissed(storage, now + INSTALL_DISMISS_MS), false);
  assert.equal(storage.has(INSTALL_DISMISS_KEY), false);
});

test('dismissal ignores invalid values and tolerates unavailable storage', () => {
  assert.equal(
    isInstallDismissed(memoryStorage({ [INSTALL_DISMISS_KEY]: 'not-a-time' }), 1000),
    false,
  );
  assert.equal(isInstallDismissed(memoryStorage({ [INSTALL_DISMISS_KEY]: '0' }), 1000), false);
  assert.equal(isInstallDismissed(null, 1000), false);
  dismissInstall(null, 1000);

  const throwing = {
    getItem() {
      throw new Error('blocked');
    },
    setItem() {
      throw new Error('blocked');
    },
    removeItem() {
      throw new Error('blocked');
    },
  };
  assert.equal(isInstallDismissed(throwing, 1000), false);
  assert.doesNotThrow(() => dismissInstall(throwing, 1000));
  const expiredThrowing = {
    ...throwing,
    getItem() {
      return String(1000);
    },
  };
  assert.equal(isInstallDismissed(expiredThrowing, 1000 + INSTALL_DISMISS_MS), false);
});

test('beforeinstallprompt is captured and promptInstall returns the user choice', async () => {
  const win = createFakeWindow();
  const controller = createInstallPromptController(win);
  const notifications = [];
  const unsubscribe = controller.subscribe(() => notifications.push(controller.canInstall()));

  assert.equal(controller.canInstall(), false);
  assert.equal((await controller.promptInstall()).outcome, 'unavailable');

  const detach = controller.init();
  controller.init();

  const event = fakePromptEvent('accepted', { platform: 'web' });
  win.dispatch('beforeinstallprompt', event);
  assert.equal(event.defaultPrevented, true);
  assert.equal(controller.canInstall(), true);
  assert.deepEqual(notifications, [true]);

  const pending = controller.promptInstall();
  assert.equal(controller.canInstall(), true);
  const result = await pending;
  assert.deepEqual(result, { outcome: 'accepted', platform: 'web' });
  assert.equal(event.promptCalls, 1);
  assert.equal(controller.canInstall(), false);
  assert.deepEqual(notifications, [true, false]);

  assert.equal((await controller.promptInstall()).outcome, 'unavailable');
  assert.equal(notifications.length, 2);

  const dismissed = fakePromptEvent('dismissed', { platform: 'android' });
  win.dispatch('beforeinstallprompt', dismissed);
  assert.deepEqual(await controller.promptInstall(), {
    outcome: 'dismissed',
    platform: 'android',
  });

  unsubscribe();
  detach();
  assert.equal(win.listenerCount('beforeinstallprompt'), 0);
  assert.equal(win.listenerCount('appinstalled'), 0);
});

test('controller handles appinstalled, failed prompts and malformed events', async () => {
  const win = createFakeWindow();
  const controller = createInstallPromptController(win);
  const detach = controller.init();

  const malformed = { preventDefault() {} };
  win.dispatch('beforeinstallprompt', malformed);
  assert.equal(controller.canInstall(), false);

  win.dispatch('beforeinstallprompt', fakePromptEvent('accepted'));
  assert.equal(controller.canInstall(), true);
  win.dispatch('appinstalled', {});
  assert.equal(controller.canInstall(), false);

  win.dispatch('beforeinstallprompt', fakePromptEvent('accepted', { promptError: true }));
  assert.equal((await controller.promptInstall()).outcome, 'unavailable');
  assert.equal(controller.canInstall(), true);

  win.dispatch('beforeinstallprompt', fakePromptEvent('accepted', { choiceError: true }));
  assert.equal((await controller.promptInstall()).outcome, 'unavailable');
  assert.equal(controller.canInstall(), true);

  win.dispatch('beforeinstallprompt', fakePromptEvent('accepted'));
  const first = controller.promptInstall();
  assert.equal((await controller.promptInstall()).outcome, 'unavailable');
  assert.equal((await first).outcome, 'accepted');
  assert.equal(controller.canInstall(), false);

  detach();
  assert.equal(createInstallPromptController(null).init()(), undefined);
});
