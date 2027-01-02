import { expect, test } from './support';

test('theme selector in Settings switches Light -> Dark -> System and persists across reload', async ({
  page,
}) => {
  await page.emulateMedia({ colorScheme: 'light' });
  await page.setViewportSize({ width: 1440, height: 900 });
  await page.goto('/settings#appearance');

  const appearance = page.getByRole('radiogroup', { name: 'Appearance' });
  await expect(appearance).toBeVisible();
  await expect(appearance.getByRole('radio', { name: 'System' })).toHaveAttribute(
    'aria-checked',
    'true',
  );
  await expect(page.locator('html')).toHaveAttribute('data-theme', 'light');
  await expect(page.locator('meta[name="theme-color"]')).toHaveAttribute('content', '#FFFFFF');

  await appearance.getByRole('radio', { name: 'Light' }).click();
  await expect(appearance.getByRole('radio', { name: 'Light' })).toHaveAttribute(
    'aria-checked',
    'true',
  );
  await expect(page.locator('html')).toHaveAttribute('data-theme', 'light');

  await appearance.getByRole('radio', { name: 'Dark' }).click();
  await expect(appearance.getByRole('radio', { name: 'Dark' })).toHaveAttribute(
    'aria-checked',
    'true',
  );
  await expect(page.locator('html')).toHaveAttribute('data-theme', 'dark');
  await expect(page.locator('meta[name="theme-color"]')).toHaveAttribute('content', '#0B0E14');

  const stored = await page.evaluate(() => window.localStorage.getItem('wt_theme_mode_v1'));
  expect(stored).toBe('dark');

  await page.reload();
  await expect(page.locator('html')).toHaveAttribute('data-theme', 'dark');
  await expect(page.locator('meta[name="theme-color"]')).toHaveAttribute('content', '#0B0E14');
  await expect(
    page.getByRole('radiogroup', { name: 'Appearance' }).getByRole('radio', { name: 'Dark' }),
  ).toHaveAttribute('aria-checked', 'true');

  // Switch back to System and verify it follows OS preference.
  await page.emulateMedia({ colorScheme: 'light' });
  await page
    .getByRole('radiogroup', { name: 'Appearance' })
    .getByRole('radio', { name: 'System' })
    .click();
  await expect(page.locator('html')).toHaveAttribute('data-theme', 'light');

  await page.emulateMedia({ colorScheme: 'dark' });
  await expect(page.locator('html')).toHaveAttribute('data-theme', 'dark');
  await expect(page.locator('meta[name="theme-color"]')).toHaveAttribute('content', '#0B0E14');
});

test('header toggle flips theme and dark mode renders cleanly on desktop and mobile', async ({
  page,
}) => {
  await page.emulateMedia({ colorScheme: 'light' });
  await page.setViewportSize({ width: 1440, height: 900 });
  await page.goto('/');

  const toggle = page.locator('.theme-toggle');
  await expect(toggle).toBeVisible();
  await expect(toggle).toHaveAttribute('aria-label', 'Switch to dark mode');
  const box = await toggle.boundingBox();
  expect(box?.width).toBeGreaterThanOrEqual(40);
  expect(box?.height).toBeGreaterThanOrEqual(40);

  await toggle.click();
  await expect(page.locator('html')).toHaveAttribute('data-theme', 'dark');
  await expect(toggle).toHaveAttribute('aria-label', 'Switch to light mode');

  const coreRoutes = ['/', '/assets', '/loans', '/expenses', '/settings'];
  for (const route of coreRoutes) {
    await page.goto(route);
    await expect(page.locator('html')).toHaveAttribute('data-theme', 'dark');
    const metrics = await page.evaluate(() => {
      const doc = document.documentElement;
      const bodyStyle = getComputedStyle(document.body);
      return {
        overflowX: doc.scrollWidth - doc.clientWidth,
        bg: bodyStyle.backgroundColor,
        color: bodyStyle.color,
      };
    });
    expect(metrics.overflowX, `desktop horizontal overflow on ${route}`).toBeLessThanOrEqual(1);
    expect(metrics.bg, `dark body background on ${route}`).toBe('rgb(11, 14, 20)');
    expect(metrics.color, `dark body text on ${route}`).toBe('rgb(238, 242, 247)');
  }

  // Verify mobile viewport has zero horizontal overflow in dark mode.
  await page.setViewportSize({ width: 390, height: 844 });
  for (const route of ['/', '/settings']) {
    await page.goto(route);
    const overflowX = await page.evaluate(
      () => document.documentElement.scrollWidth - document.documentElement.clientWidth,
    );
    expect(overflowX, `mobile horizontal overflow on ${route}`).toBeLessThanOrEqual(1);
  }

  // Toggle back to light mode from the header.
  await page.locator('.theme-toggle').click();
  await expect(page.locator('html')).toHaveAttribute('data-theme', 'light');
  await expect(page.locator('meta[name="theme-color"]')).toHaveAttribute('content', '#FFFFFF');
});
