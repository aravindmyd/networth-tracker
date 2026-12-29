import { readFileSync } from 'node:fs';
import { fileURLToPath } from 'node:url';
import type { Page } from '@playwright/test';
import {
  assertNoHorizontalOverflow,
  expect,
  test,
} from './support';

const CLIENT_VERSION = (
  JSON.parse(
    readFileSync(fileURLToPath(new URL('../package.json', import.meta.url)), 'utf8'),
  ) as { version: string }
).version;

interface VersionReply {
  status: number;
  body: unknown;
  delay?: Promise<void>;
}

async function mockVersion(page: Page, getReply: () => VersionReply) {
  await page.route('**/api/v1/version', async (route) => {
    const reply = getReply();
    if (reply.delay) await reply.delay;
    await route.fulfill({
      status: reply.status,
      contentType: 'application/json',
      body: JSON.stringify(reply.body),
    });
  });
}

test('app updates checks versions with loading, up-to-date and update available states', async ({
  page,
}) => {
  let reply: VersionReply = { status: 200, body: { version: CLIENT_VERSION } };
  await mockVersion(page, () => reply);

  await page.goto('/settings#app-updates');
  const section = page.locator('#app-updates');
  await expect(section).toBeVisible();
  await expect(section.getByRole('heading', { name: 'App updates' })).toBeVisible();
  const clientRow = section.locator('.app-updates-version').filter({ hasText: 'Client version' });
  const serverRow = section.locator('.app-updates-version').filter({ hasText: 'Server version' });
  await expect(clientRow).toContainText(CLIENT_VERSION);
  await expect(serverRow).toContainText('Not checked');

  let release = () => {};
  const gate = new Promise<void>((resolve) => {
    release = resolve;
  });
  reply = { status: 200, body: { version: CLIENT_VERSION }, delay: gate };
  await section.getByRole('button', { name: 'Check for updates' }).click();
  const checkingButton = section.getByRole('button', { name: 'Checking…' });
  await expect(checkingButton).toBeVisible();
  await expect(checkingButton).toBeDisabled();
  await expect(section.getByRole('status')).toContainText('Checking for updates…');
  release();

  await expect(section.getByRole('button', { name: 'Check for updates' })).toBeEnabled();
  await expect(section.getByRole('status')).toContainText('Wealth Tracker is up to date.');
  await expect(serverRow).toContainText(CLIENT_VERSION);

  reply = { status: 200, body: { version: '9.9.9' } };
  await section.getByRole('button', { name: 'Check for updates' }).click();
  await expect(section.getByRole('status')).toContainText(
    `Update available. The server is running 9.9.9, while this browser has ${CLIENT_VERSION}.`,
  );
  await expect(serverRow).toContainText('9.9.9');
  await expect(section.getByRole('button', { name: 'Reload' })).toBeVisible();
});

test('app updates shows an accessible error and retries cleanly', async ({ page }) => {
  let fail = true;
  await mockVersion(page, () =>
    fail
      ? {
          status: 404,
          body: {
            error: {
              code: 'not_found',
              message: 'Version temporarily unavailable',
              details: null,
              request_id: 'req_e2e_version',
            },
            detail: 'Version temporarily unavailable',
          },
        }
      : { status: 200, body: { version: CLIENT_VERSION } },
  );

  await page.goto('/settings#app-updates');
  const section = page.locator('#app-updates');
  await section.getByRole('button', { name: 'Check for updates' }).click();
  const alert = section.getByRole('alert');
  await expect(alert).toContainText(
    'Could not check for updates. Version temporarily unavailable',
  );
  await expect(section.getByRole('status')).not.toContainText('up to date');
  const retry = section.getByRole('button', { name: 'Try again' });
  await expect(retry).toBeVisible();

  fail = false;
  await retry.click();
  await expect(section.getByRole('alert')).toHaveCount(0);
  await expect(section.getByRole('status')).toContainText('Wealth Tracker is up to date.');
  await expect(section.getByRole('button', { name: 'Check for updates' })).toBeEnabled();
});

test('app updates section fits desktop and mobile without overflow or tiny text', async ({
  page,
}) => {
  for (const viewport of [
    { label: 'desktop', width: 1440, height: 900 },
    { label: 'mobile', width: 390, height: 844 },
  ]) {
    await page.setViewportSize({ width: viewport.width, height: viewport.height });
    await page.goto('/settings#app-updates');
    const section = page.locator('#app-updates');
    await expect(section).toBeVisible();
    await expect(section).toContainText('docker compose pull && docker compose up -d');
    await expect(section).toContainText(
      'Self-hosted or Docker server image updates happen on the host.',
    );
    await expect(section).toContainText(
      'it cannot pull or update the server container from the browser',
    );
    await assertNoHorizontalOverflow(page, `${viewport.label} app updates`);

    const tinyText = await section.evaluate((element) => {
      const offenders: string[] = [];
      for (const candidate of element.querySelectorAll<HTMLElement>('*')) {
        const style = getComputedStyle(candidate);
        if (
          style.display === 'none' ||
          style.visibility === 'hidden' ||
          candidate.getClientRects().length === 0 ||
          !candidate.textContent?.trim()
        ) {
          continue;
        }
        if (parseFloat(style.fontSize) < 12) {
          offenders.push(`${candidate.tagName}.${candidate.className}:${style.fontSize}`);
        }
      }
      return offenders;
    });
    expect(tinyText, `${viewport.label} sub-12px text`).toEqual([]);

    if (viewport.width === 390) {
      await expect(page.locator('#settings-trigger-app-updates')).toHaveAttribute(
        'aria-expanded',
        'true',
      );
      await expect(section.getByRole('heading', { name: 'App updates' })).toBeVisible();
    } else {
      await expect(
        page
          .getByRole('navigation', { name: 'Settings sections' })
          .getByRole('link', { name: 'App updates' }),
      ).toHaveAttribute('aria-current', 'page');
    }
  }
});
