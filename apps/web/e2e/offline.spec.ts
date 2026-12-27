import type { Browser, Page } from '@playwright/test';
import {
  AUTH_STATE_PATH,
  BASE_URL,
  blockExternalRequests,
  expect,
  test,
} from './support';

async function openSignedInPage(browser: Browser): Promise<{ page: Page; close: () => Promise<void> }> {
  const context = await browser.newContext({
    baseURL: BASE_URL,
    serviceWorkers: 'allow',
    storageState: AUTH_STATE_PATH,
    timezoneId: 'Asia/Kolkata',
  });
  await blockExternalRequests(context);
  const page = await context.newPage();
  return { page, close: () => context.close() };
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

async function dispatchUpdateAvailable(page: Page): Promise<void> {
  await page.evaluate(() => {
    navigator.serviceWorker.dispatchEvent(
      new MessageEvent('message', { data: { type: 'SW_UPDATE_AVAILABLE' } }),
    );
  });
}

test('offline shell loads and the notice says figures may be out of date', async ({ browser }) => {
  const { page, close } = await openSignedInPage(browser);
  try {
    await page.goto('/');
    await expect(page.getByRole('heading', { name: 'Dashboard' })).toBeVisible();
    await waitForServiceWorkerControl(page);

    await page.context().setOffline(true);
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
      await page.context().setOffline(false);
    }
  } finally {
    await close();
  }
});

test('network failure while online shows the offline notice', async ({ browser }) => {
  const { page, close } = await openSignedInPage(browser);
  try {
    await page.goto('/');
    await expect(page.getByRole('heading', { name: 'Dashboard' })).toBeVisible();
    await page.route('**/api/v1/**', (route) => route.abort('failed'));
    await page.reload({ waitUntil: 'domcontentloaded' });
    const notice = page
      .getByRole('status')
      .filter({ hasText: /figures shown may be out of date/i });
    await expect(notice).toBeVisible();
  } finally {
    await close();
  }
});

test('update banner appears for a waiting worker, reloads once, and can be dismissed', async ({
  browser,
}) => {
  const { page, close } = await openSignedInPage(browser);
  try {
    await page.goto('/');
    await expect(page.getByRole('heading', { name: 'Dashboard' })).toBeVisible();
    await waitForServiceWorkerControl(page);

    await dispatchUpdateAvailable(page);
    const banner = page.getByRole('status').filter({ hasText: 'A new version is ready.' });
    await expect(banner).toBeVisible();
    const reload = banner.getByRole('button', { name: 'Reload' });
    await expect(reload).toBeVisible();

    await page.evaluate(() => {
      (window as unknown as { __wtUpdateMarker?: boolean }).__wtUpdateMarker = true;
    });
    await reload.click();
    await page.waitForFunction(
      () => !(window as unknown as { __wtUpdateMarker?: boolean }).__wtUpdateMarker,
    );
    await expect(page.getByRole('heading', { name: 'Dashboard' })).toBeVisible();

    await dispatchUpdateAvailable(page);
    const bannerAgain = page.getByRole('status').filter({ hasText: 'A new version is ready.' });
    await expect(bannerAgain).toBeVisible();
    await bannerAgain.getByRole('button', { name: 'Dismiss update notice' }).click();
    await expect(bannerAgain).toBeHidden();
  } finally {
    await close();
  }
});
