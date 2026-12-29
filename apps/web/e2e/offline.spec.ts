import { readFileSync, writeFileSync } from 'node:fs';
import { fileURLToPath } from 'node:url';
import type { Browser, BrowserContext, Page } from '@playwright/test';
import {
  AUTH_STATE_PATH,
  BASE_URL,
  blockExternalRequests,
  expect,
  test,
} from './support';

async function openSignedInContext(
  browser: Browser,
  viewport?: { width: number; height: number },
): Promise<BrowserContext> {
  const context = await browser.newContext({
    baseURL: BASE_URL,
    serviceWorkers: 'allow',
    storageState: AUTH_STATE_PATH,
    timezoneId: 'Asia/Kolkata',
    ...(viewport ? { viewport } : {}),
  });
  await blockExternalRequests(context);
  return context;
}

async function waitForServiceWorkerControl(page: Page): Promise<void> {
  await page.evaluate(async () => {
    if (!('serviceWorker' in navigator)) throw new Error('Service workers are unavailable');
    await navigator.serviceWorker.ready;
    if (navigator.serviceWorker.controller) return;
    await new Promise<void>((resolve) => {
      const timer = window.setTimeout(resolve, 10_000);
      navigator.serviceWorker.addEventListener(
        'controllerchange',
        () => {
          window.clearTimeout(timer);
          resolve();
        },
        { once: true },
      );
    });
  });
  expect(await page.evaluate(() => Boolean(navigator.serviceWorker.controller))).toBe(true);
}

function updateBanner(page: Page) {
  return page.getByRole('status').filter({ hasText: 'A new version is ready.' });
}

function reloadButton(page: Page) {
  return page.getByRole('button', { name: 'Reload' });
}

function dismissButton(page: Page) {
  return page.getByRole('button', { name: 'Dismiss update notice' });
}

const DIST_SERVICE_WORKER_PATH = fileURLToPath(new URL('../dist/sw.js', import.meta.url));

function setBuiltServiceWorkerVersion(version: string): () => void {
  const original = readFileSync(DIST_SERVICE_WORKER_PATH, 'utf8');
  const updated = original.replace(
    /const CACHE_VERSION = '[^']+';/,
    `const CACHE_VERSION = '${version}';`,
  );
  if (!updated.includes(`const CACHE_VERSION = '${version}';`)) {
    throw new Error('Could not stamp test CACHE_VERSION into dist/sw.js');
  }
  writeFileSync(DIST_SERVICE_WORKER_PATH, updated);
  return () => writeFileSync(DIST_SERVICE_WORKER_PATH, original);
}

async function requestServiceWorkerUpdate(page: Page): Promise<void> {
  await page.evaluate(async () => {
    const registration = await navigator.serviceWorker.getRegistration();
    if (!registration) throw new Error('Service worker is not registered');
    await registration.update();
  });
}

async function waitForWaitingWorker(page: Page): Promise<void> {
  await expect
    .poll(
      () =>
        page.evaluate(async () => {
          const registration = await navigator.serviceWorker.getRegistration();
          return Boolean(registration?.waiting);
        }),
      { timeout: 15_000 },
    )
    .toBe(true);
}

async function activeServiceWorkerVersion(page: Page): Promise<string | null> {
  return page.evaluate(
    () =>
      new Promise<string | null>((resolve) => {
        const controller = navigator.serviceWorker.controller;
        if (!controller) {
          resolve(null);
          return;
        }
        const channel = new MessageChannel();
        const timer = window.setTimeout(() => resolve(null), 2_000);
        channel.port1.onmessage = (event) => {
          window.clearTimeout(timer);
          const data = event.data as { type?: string; version?: string } | null;
          resolve(
            data?.type === 'SW_VERSION' && typeof data.version === 'string'
              ? data.version
              : null,
          );
        };
        controller.postMessage({ type: 'GET_VERSION' }, [channel.port2]);
      }),
  );
}

async function markDocument(page: Page, marker: string): Promise<void> {
  await page.evaluate((name) => {
    (window as unknown as Record<string, unknown>)[name] = true;
  }, marker);
}

async function waitForNewDocument(page: Page, marker: string): Promise<void> {
  await page.waitForFunction((name) => !(name in window), marker);
}

async function dispatchUpdateMessage(page: Page, version: string): Promise<void> {
  await page.evaluate((value) => {
    navigator.serviceWorker.dispatchEvent(
      new MessageEvent('message', {
        data: { type: 'SW_UPDATE_AVAILABLE', version: value },
      }),
    );
  }, version);
}

test('offline shell loads and the notice says figures may be out of date', async ({ browser }) => {
  const context = await openSignedInContext(browser);
  try {
    const page = await context.newPage();
    await page.goto('/');
    await expect(page.getByRole('heading', { name: 'Dashboard' })).toBeVisible();
    await waitForServiceWorkerControl(page);

    await context.setOffline(true);
    try {
      await page.reload({ waitUntil: 'domcontentloaded' });
      await expect(page.locator('#root')).not.toBeEmpty();
      await expect(page.getByRole('heading', { name: 'We could not open your ledger' })).toBeVisible();
      const notice = page
        .getByRole('status')
        .filter({ hasText: /figures shown may be out of date/i });
      await expect(notice).toBeVisible();
      await expect(notice).toContainText(/offline or server unreachable/i);
    } finally {
      await context.setOffline(false);
    }
  } finally {
    await context.close();
  }
});

test('network failure while online shows the offline notice', async ({ browser }) => {
  const context = await openSignedInContext(browser);
  try {
    const page = await context.newPage();
    await page.goto('/');
    await expect(page.getByRole('heading', { name: 'Dashboard' })).toBeVisible();
    await page.route('**/api/v1/**', (route) => route.abort('failed'));
    await page.reload({ waitUntil: 'domcontentloaded' });
    const notice = page
      .getByRole('status')
      .filter({ hasText: /figures shown may be out of date/i });
    await expect(notice).toBeVisible();
  } finally {
    await context.close();
  }
});

test('notice stack stays above the topbar without covering it at rest and while scrolling', async ({
  browser,
}) => {
  for (const viewport of [
    { width: 1440, height: 1000 },
    { width: 390, height: 844 },
  ]) {
    const context = await openSignedInContext(browser, viewport);
    try {
      const page = await context.newPage();
      await page.goto('/');
      await expect(page.getByRole('heading', { name: 'Dashboard' })).toBeVisible();
      await waitForServiceWorkerControl(page);
      await page.waitForLoadState('networkidle');

      await context.setOffline(true);
      await page.evaluate(() => {
        navigator.serviceWorker.dispatchEvent(
          new MessageEvent('message', {
            data: { type: 'SW_UPDATE_AVAILABLE', version: `layout-${window.innerWidth}` },
          }),
        );
      });
      await expect(page.locator('.offline-banner')).toBeVisible();
      await expect(page.locator('.update-banner')).toBeVisible();
      await page.waitForFunction(() => {
        const notices = document.querySelector<HTMLElement>('.app-notices');
        if (!notices) return false;
        return (
          document.documentElement.style.getPropertyValue('--app-notices-height') ===
          `${Math.ceil(notices.getBoundingClientRect().height)}px`
        );
      });

      const measure = () =>
        page.evaluate(() => {
          const rect = (selector: string) => {
            const element = document.querySelector<HTMLElement>(selector);
            if (!element) return null;
            const bounds = element.getBoundingClientRect();
            return {
              top: bounds.top,
              bottom: bounds.bottom,
              left: bounds.left,
              right: bounds.right,
              width: bounds.width,
              height: bounds.height,
            };
          };
          const button = Array.from(
            document.querySelectorAll<HTMLElement>('.topbar-actions button'),
          ).find((candidate) => {
            const style = getComputedStyle(candidate);
            const bounds = candidate.getBoundingClientRect();
            return (
              style.display !== 'none' &&
              style.visibility !== 'hidden' &&
              bounds.width > 0 &&
              bounds.height > 0
            );
          });
          let covered: boolean | null = null;
          if (button) {
            const bounds = button.getBoundingClientRect();
            const top = document.elementFromPoint(
              bounds.left + bounds.width / 2,
              bounds.top + bounds.height / 2,
            );
            covered = !(top === button || button.contains(top));
          }
          return {
            offline: rect('.offline-banner'),
            update: rect('.update-banner'),
            notices: rect('.app-notices'),
            topbar: rect('.topbar'),
            sidebar: rect('.sidebar'),
            sidebarFoot: rect('.sidebar-foot'),
            covered,
            scrollY: window.scrollY,
            viewportHeight: window.innerHeight,
          };
        });

      const assertGeometry = async (label: string) => {
        const geometry = await measure();
        expect(geometry.offline, `${label}: offline banner`).not.toBeNull();
        expect(geometry.update, `${label}: update banner`).not.toBeNull();
        expect(geometry.topbar, `${label}: topbar`).not.toBeNull();
        const offline = geometry.offline!;
        const update = geometry.update!;
        const topbar = geometry.topbar!;
        expect(offline.top, `${label}: offline top`).toBeGreaterThanOrEqual(-1);
        expect(offline.bottom, `${label}: offline/update overlap`).toBeLessThanOrEqual(
          update.top + 1,
        );
        expect(update.bottom, `${label}: update/topbar overlap`).toBeLessThanOrEqual(
          topbar.top + 1,
        );
        expect(topbar.top, `${label}: topbar within viewport`).toBeGreaterThanOrEqual(-1);
        expect(topbar.top, `${label}: topbar visible`).toBeLessThan(geometry.viewportHeight);
        expect(topbar.height, `${label}: topbar height`).toBeGreaterThan(40);
        expect(geometry.covered, `${label}: topbar button covered`).toBe(false);
        expect(update.bottom, `${label}: update banner visible`).toBeLessThanOrEqual(
          geometry.viewportHeight,
        );
        if (viewport.width === 1440) {
          expect(geometry.notices, `${label}: notices`).not.toBeNull();
          expect(geometry.sidebar, `${label}: sidebar`).not.toBeNull();
          expect(geometry.sidebarFoot, `${label}: sidebar foot`).not.toBeNull();
          const notices = geometry.notices!;
          const sidebar = geometry.sidebar!;
          const sidebarFoot = geometry.sidebarFoot!;
          expect(sidebar.top, `${label}: sidebar below notices`).toBeGreaterThanOrEqual(
            notices.bottom - 1,
          );
          expect(sidebar.bottom, `${label}: sidebar bottom within viewport`).toBeLessThanOrEqual(
            geometry.viewportHeight + 1,
          );
          expect(
            sidebar.height,
            `${label}: sidebar height fits remaining viewport`,
          ).toBeLessThanOrEqual(geometry.viewportHeight - notices.height + 1);
          expect(sidebarFoot.top, `${label}: sidebar foot visible top`).toBeGreaterThanOrEqual(
            sidebar.top - 1,
          );
          expect(
            sidebarFoot.bottom,
            `${label}: sidebar foot within viewport`,
          ).toBeLessThanOrEqual(geometry.viewportHeight + 1);
        }
      };

      await assertGeometry(`${viewport.width}px top`);

      await page.evaluate(() => {
        const spacer = document.createElement('div');
        spacer.style.height = '1600px';
        document.querySelector('main')?.appendChild(spacer);
        window.scrollTo(0, 700);
      });
      await page.waitForFunction(() => window.scrollY > 500);
      await page.waitForTimeout(100);
      await assertGeometry(`${viewport.width}px scrolled`);
    } finally {
      await context.close();
    }
  }
});

test('waiting service worker update activates on Reload and reloads exactly once', async ({
  browser,
}) => {
  const context = await openSignedInContext(browser);
  let restoreServiceWorker: (() => void) | null = null;
  try {
    const page = await context.newPage();
    let loads = 0;
    page.on('load', () => {
      loads += 1;
    });
    await page.goto('/');
    await expect(page.getByRole('heading', { name: 'Dashboard' })).toBeVisible();
    await waitForServiceWorkerControl(page);
    const oldCaches = await page.evaluate(() => caches.keys());
    expect(oldCaches.some((name) => name.startsWith('wealth-tracker-shell-'))).toBe(true);

    const version = 'test-update-reload-once';
    restoreServiceWorker = setBuiltServiceWorkerVersion(version);
    await requestServiceWorkerUpdate(page);
    await waitForWaitingWorker(page);
    await expect(updateBanner(page)).toBeVisible();
    await expect(reloadButton(page)).toBeVisible();

    const loadsBeforeReload = loads;
    await markDocument(page, '__wtReloadMarker');
    await reloadButton(page).click();
    await waitForNewDocument(page, '__wtReloadMarker');
    await expect(page.getByRole('heading', { name: 'Dashboard' })).toBeVisible();
    await page.waitForTimeout(500);
    expect(loads).toBe(loadsBeforeReload + 1);
    expect(await activeServiceWorkerVersion(page)).toBe(version);

    const newCaches = await page.evaluate(() => caches.keys());
    expect(newCaches).toContain(`wealth-tracker-shell-${version}`);
    expect(newCaches).toContain(`wealth-tracker-assets-${version}`);
    for (const oldCache of oldCaches) expect(newCaches).not.toContain(oldCache);
    await expect(updateBanner(page)).toHaveCount(0);
  } finally {
    restoreServiceWorker?.();
    await context.close();
  }
});

test('another tab applying the update reloads a tab with an open banner once', async ({
  browser,
}) => {
  const context = await openSignedInContext(browser);
  let restoreServiceWorker: (() => void) | null = null;
  try {
    const pageA = await context.newPage();
    const pageB = await context.newPage();
    let loadsA = 0;
    let loadsB = 0;
    pageA.on('load', () => {
      loadsA += 1;
    });
    pageB.on('load', () => {
      loadsB += 1;
    });
    await Promise.all([pageA.goto('/'), pageB.goto('/')]);
    await expect(pageA.getByRole('heading', { name: 'Dashboard' })).toBeVisible();
    await expect(pageB.getByRole('heading', { name: 'Dashboard' })).toBeVisible();
    await waitForServiceWorkerControl(pageA);
    await waitForServiceWorkerControl(pageB);

    const version = 'test-update-other-tab';
    restoreServiceWorker = setBuiltServiceWorkerVersion(version);
    await requestServiceWorkerUpdate(pageA);
    await waitForWaitingWorker(pageA);
    await expect(updateBanner(pageA)).toBeVisible();
    await expect(updateBanner(pageB)).toBeVisible();

    const beforeA = loadsA;
    const beforeB = loadsB;
    await markDocument(pageA, '__wtTabAMarker');
    await markDocument(pageB, '__wtTabBMarker');
    await reloadButton(pageB).click();
    await Promise.all([
      waitForNewDocument(pageA, '__wtTabAMarker'),
      waitForNewDocument(pageB, '__wtTabBMarker'),
    ]);
    await expect(pageA.getByRole('heading', { name: 'Dashboard' })).toBeVisible();
    await expect(pageB.getByRole('heading', { name: 'Dashboard' })).toBeVisible();
    await pageA.waitForTimeout(500);
    expect(loadsA).toBe(beforeA + 1);
    expect(loadsB).toBe(beforeB + 1);
    expect(await activeServiceWorkerVersion(pageA)).toBe(version);
    expect(await activeServiceWorkerVersion(pageB)).toBe(version);
    await expect(updateBanner(pageA)).toHaveCount(0);
    await expect(updateBanner(pageB)).toHaveCount(0);
  } finally {
    restoreServiceWorker?.();
    await context.close();
  }
});

test('dismissal persists per version and a newer version shows again', async ({ browser }) => {
  const context = await openSignedInContext(browser);
  let restoreServiceWorker: (() => void) | null = null;
  try {
    const page = await context.newPage();
    await page.goto('/');
    await expect(page.getByRole('heading', { name: 'Dashboard' })).toBeVisible();
    await waitForServiceWorkerControl(page);

    const version = 'test-dismiss-v2';
    restoreServiceWorker = setBuiltServiceWorkerVersion(version);
    await requestServiceWorkerUpdate(page);
    await waitForWaitingWorker(page);
    await expect(updateBanner(page)).toBeVisible();
    await dismissButton(page).click();
    await expect(updateBanner(page)).toHaveCount(0);

    await page.reload();
    await expect(page.getByRole('heading', { name: 'Dashboard' })).toBeVisible();
    await waitForServiceWorkerControl(page);
    await expect
      .poll(() => page.evaluate(() => sessionStorage.getItem('wt.updateDismissedVersion')))
      .toBe(version);
    await page.waitForTimeout(500);
    await expect(updateBanner(page)).toHaveCount(0);

    await dispatchUpdateMessage(page, 'test-dismiss-v3');
    await expect(updateBanner(page)).toBeVisible();
    expect(
      await page.evaluate(() => sessionStorage.getItem('wt.updateDismissedVersion')),
    ).toBeNull();
  } finally {
    restoreServiceWorker?.();
    await context.close();
  }
});

test('Reload without a waiting worker falls back to an immediate single reload', async ({
  browser,
}) => {
  const context = await openSignedInContext(browser);
  try {
    const page = await context.newPage();
    let loads = 0;
    page.on('load', () => {
      loads += 1;
    });
    await page.goto('/');
    await expect(page.getByRole('heading', { name: 'Dashboard' })).toBeVisible();
    await waitForServiceWorkerControl(page);

    await dispatchUpdateMessage(page, 'test-no-waiting-worker');
    await expect(updateBanner(page)).toBeVisible();
    const loadsBeforeReload = loads;
    await markDocument(page, '__wtFallbackMarker');
    await reloadButton(page).click();
    await waitForNewDocument(page, '__wtFallbackMarker');
    await expect(page.getByRole('heading', { name: 'Dashboard' })).toBeVisible();
    await page.waitForTimeout(500);
    expect(loads).toBe(loadsBeforeReload + 1);
  } finally {
    await context.close();
  }
});

test('settings detects a waiting service worker on mount and activates it via Update now', async ({
  browser,
}) => {
  const context = await openSignedInContext(browser);
  let restoreServiceWorker: (() => void) | null = null;
  try {
    const page = await context.newPage();
    let loads = 0;
    page.on('load', () => {
      loads += 1;
    });
    await page.goto('/');
    await expect(page.getByRole('heading', { name: 'Dashboard' })).toBeVisible();
    await waitForServiceWorkerControl(page);

    const version = 'test-settings-update-now';
    restoreServiceWorker = setBuiltServiceWorkerVersion(version);
    await requestServiceWorkerUpdate(page);
    await waitForWaitingWorker(page);

    // A fresh settings load has no SW_UPDATE_AVAILABLE message; it detects registration.waiting.
    await page.goto('/settings#app-updates');
    await expect(page.getByRole('heading', { name: 'Settings' })).toBeVisible();
    const section = page.locator('#app-updates');
    await expect(section).toBeVisible();
    await expect(section.getByRole('status')).toContainText(
      'Update available. A new app version is ready on this device.',
    );
    const updateButton = section.getByRole('button', { name: 'Update now' });
    await expect(updateButton).toBeVisible();

    const loadsBeforeReload = loads;
    await markDocument(page, '__wtSettingsUpdateMarker');
    await updateButton.click();
    await waitForNewDocument(page, '__wtSettingsUpdateMarker');
    await expect(page.getByRole('heading', { name: 'Settings' })).toBeVisible();
    await page.waitForTimeout(500);
    expect(loads).toBe(loadsBeforeReload + 1);
    expect(await activeServiceWorkerVersion(page)).toBe(version);

    const newCaches = await page.evaluate(() => caches.keys());
    expect(newCaches).toContain(`wealth-tracker-shell-${version}`);
    await expect(page.locator('#app-updates').getByRole('button', { name: 'Update now' })).toHaveCount(0);
    await expect(page.locator('.update-banner')).toHaveCount(0);
  } finally {
    restoreServiceWorker?.();
    await context.close();
  }
});
