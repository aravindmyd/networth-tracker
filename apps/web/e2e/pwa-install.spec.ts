import type { Page } from '@playwright/test';
import {
  AUTH_STATE_PATH,
  expect,
  expectNoPageDiagnostics,
  openFreshPage,
  test,
} from './support';

const DISMISS_KEY = 'wt:pwa-install-dismissed-at';

async function dispatchBeforeInstallPrompt(
  page: Page,
  outcome: 'accepted' | 'dismissed' = 'accepted',
  options: { failPrompt?: boolean; holdPrompt?: boolean } = {},
) {
  await page.evaluate(
    ({ choiceOutcome, failPrompt, holdPrompt }) => {
      const win = window as unknown as {
        __installPromptCalled: boolean;
        __resolveInstallPrompt?: () => void;
      };
      win.__installPromptCalled = false;
      win.__resolveInstallPrompt = undefined;
      const event = new Event('beforeinstallprompt', { cancelable: true }) as Event & {
        prompt: () => Promise<void>;
        userChoice: Promise<{ outcome: 'accepted' | 'dismissed'; platform: string }>;
      };
      event.prompt = async () => {
        win.__installPromptCalled = true;
        if (failPrompt) throw new Error('Prompt rejected');
        if (holdPrompt) {
          await new Promise<void>((resolve) => {
            win.__resolveInstallPrompt = resolve;
          });
        }
      };
      event.userChoice = Promise.resolve({ outcome: choiceOutcome, platform: 'web' });
      window.dispatchEvent(event);
    },
    { choiceOutcome: outcome, failPrompt: options.failPrompt ?? false, holdPrompt: options.holdPrompt ?? false },
  );
}

test('install card is hidden on desktop without an install prompt', async ({ page }) => {
  await page.goto('/settings');
  await expect(page.getByRole('heading', { name: 'Settings' })).toBeVisible();
  await expect(page.locator('.install-group')).toHaveCount(0);
  const nav = page.getByRole('navigation', { name: 'Settings sections' });
  await expect(nav.getByRole('heading', { name: 'App' })).toBeVisible();
  await expect(nav.getByRole('link', { name: 'App updates' })).toBeVisible();
  await expect(nav.getByRole('link', { name: 'Install app' })).toHaveCount(0);
});

test('install card is hidden when running standalone', async ({ page }) => {
  await page.addInitScript(() => {
    const originalMatchMedia = window.matchMedia.bind(window);
    window.matchMedia = (query: string) => {
      if (query === '(display-mode: standalone)') {
        return {
          matches: true,
          media: query,
          onchange: null,
          addListener: () => {},
          removeListener: () => {},
          addEventListener: () => {},
          removeEventListener: () => {},
          dispatchEvent: () => false,
        } as MediaQueryList;
      }
      return originalMatchMedia(query);
    };
  });

  await page.goto('/settings#pwa-install');
  await expect(page.getByRole('heading', { name: 'Settings' })).toBeVisible();
  expect(
    await page.evaluate(() => window.matchMedia('(display-mode: standalone)').matches),
  ).toBe(true);
  await expect(page.locator('.install-group')).toHaveCount(0);
});

test('captured beforeinstallprompt shows Install app and triggers the native prompt', async ({
  page,
}) => {
  await page.goto('/settings#pwa-install');
  await expect(page.getByRole('heading', { name: 'Settings' })).toBeVisible();
  await expect(page.locator('.install-group')).toHaveCount(0);

  await dispatchBeforeInstallPrompt(page);
  const nav = page.getByRole('navigation', { name: 'Settings sections' });
  await expect(nav.getByRole('heading', { name: 'App' })).toBeVisible();
  await expect(nav.getByRole('link', { name: 'Install app' })).toHaveAttribute(
    'aria-current',
    'page',
  );
  const group = page.locator('.install-group');
  await expect(group).toBeVisible();
  await expect(group.getByRole('heading', { name: 'App' })).toBeVisible();
  await expect(group).toContainText('Install app');

  await group.getByRole('button', { name: 'Install app' }).click();
  await expect
    .poll(() =>
      page.evaluate(
        () => (window as unknown as { __installPromptCalled: boolean }).__installPromptCalled,
      ),
    )
    .toBe(true);
  await expect(group).toHaveCount(0);
});

test('install card stays visible with pending and failure feedback', async ({ page }) => {
  await page.goto('/settings#pwa-install');
  await dispatchBeforeInstallPrompt(page, 'accepted', { holdPrompt: true });
  const group = page.locator('.install-group');
  await expect(group).toBeVisible();

  await group.getByRole('button', { name: 'Install app' }).click();
  const pendingButton = group.getByRole('button', { name: 'Opening install prompt…' });
  await expect(pendingButton).toBeVisible();
  await expect(pendingButton).toBeDisabled();
  await expect(group).toBeVisible();

  await page.evaluate(() => {
    (window as unknown as { __resolveInstallPrompt?: () => void }).__resolveInstallPrompt?.();
  });
  await expect(group).toHaveCount(0);

  await dispatchBeforeInstallPrompt(page, 'accepted', { failPrompt: true });
  await expect(group).toBeVisible();
  await group.getByRole('button', { name: 'Install app' }).click();
  await expect(group.getByRole('status')).toContainText('not available right now');
  await expect(group).toBeVisible();
  await expect(group.getByRole('button', { name: 'Install app' })).toBeEnabled();
});

test('dismissing the install card is remembered across reloads', async ({ page }) => {
  await page.goto('/settings#pwa-install');
  await dispatchBeforeInstallPrompt(page, 'dismissed');
  const group = page.locator('.install-group');
  await expect(group).toBeVisible();

  await group.getByRole('button', { name: 'Not now' }).click();
  await expect(group).toHaveCount(0);
  expect(
    await page.evaluate((key) => window.localStorage.getItem(key), DISMISS_KEY),
  ).not.toBeNull();

  await page.reload();
  await dispatchBeforeInstallPrompt(page);
  await expect(page.getByRole('heading', { name: 'Settings' })).toBeVisible();
  await expect(page.locator('.install-group')).toHaveCount(0);
  await expect(
    page
      .getByRole('navigation', { name: 'Settings sections' })
      .getByRole('link', { name: 'Install app' }),
  ).toHaveCount(0);
});

test('iOS Safari shows install instructions sheet', async ({ browser }) => {
  const fresh = await openFreshPage(browser, {
    storageState: AUTH_STATE_PATH,
    userAgent:
      'Mozilla/5.0 (iPhone; CPU iPhone OS 17_5 like Mac OS X) AppleWebKit/605.1.15 (KHTML, like Gecko) Version/17.5 Mobile/15E148 Safari/604.1',
    viewport: { width: 390, height: 844 },
    isMobile: true,
    hasTouch: true,
  });
  try {
    const page = fresh.page;
    await page.goto('/settings#pwa-install');
    await expect(page.getByRole('heading', { name: 'Settings' })).toBeVisible();
    await expect(page.locator('#settings-trigger-pwa-install')).toHaveAttribute(
      'aria-expanded',
      'true',
    );

    const group = page.locator('.install-group');
    await expect(group).toBeVisible();
    await expect(group).toContainText('Home Screen');

    const stepsButton = group.getByRole('button', { name: 'Show install steps' });
    await stepsButton.click();
    const dialog = page.getByRole('dialog', { name: 'Install Wealth Tracker' });
    await expect(dialog).toBeVisible();
    await expect(dialog).toContainText('Share');
    await expect(dialog).toContainText('Add to Home Screen');
    await expect(dialog).toContainText('Tap Add to finish.');

    await page.keyboard.press('Escape');
    await expect(dialog).toBeHidden();
    await expect(stepsButton).toBeFocused();

    await group.getByRole('button', { name: 'Not now' }).click();
    await expect(group).toHaveCount(0);
    expect(
      await page.evaluate((key) => window.localStorage.getItem(key), DISMISS_KEY),
    ).not.toBeNull();

    await page.reload();
    await expect(page.getByRole('heading', { name: 'Settings' })).toBeVisible();
    await expect(page.locator('.install-group')).toHaveCount(0);
    expectNoPageDiagnostics(fresh.diagnostics, 'pwa install iOS settings');
  } finally {
    await fresh.close();
  }
});
