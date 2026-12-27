import {
  apiPost,
  assertNoStatCardOverflow,
  E2E_NAME,
  expect,
  test,
  uniqueSuffix,
} from './support';

test('keyboard skip link and search palette Escape smoke', async ({ page }) => {
  await page.goto('/');
  await expect(page.getByRole('heading', { name: 'Dashboard' })).toBeVisible();
  // The shell focuses <main> after route render; verify the skip link and keyboard activation.
  const skipLink = page.getByRole('link', { name: 'Skip to main content' });
  await skipLink.focus();
  await expect(skipLink).toBeFocused();
  await expect(skipLink).toBeVisible();
  await page.keyboard.press('Enter');
  await expect(page.locator('#main-content')).toBeFocused();

  await page.keyboard.press('Control+K');
  const palette = page.getByRole('dialog', { name: 'Search Wealth Tracker' });
  await expect(palette).toBeVisible();
  await expect(palette.getByRole('combobox', { name: 'Search' })).toBeFocused();
  await page.keyboard.press('Escape');
  await expect(palette).toBeHidden();
});

test('summary money values and labels never clip at 1440 to 390px', async ({ page }) => {
  const suffix = uniqueSuffix();
  const largePaise = 2_001_472_352; // ₹2,00,14,723.52
  const assetResponse = await apiPost(page, '/api/v1/assets', {
    category: 'cash',
    name: `E2E Large Cash ${suffix}`,
    invested_paise: largePaise,
    current_value_paise: largePaise,
    owner_allocations: { [E2E_NAME]: 100 },
  });
  expect(assetResponse.ok(), await assetResponse.text()).toBeTruthy();
  const loanResponse = await apiPost(page, '/api/v1/loans', {
    type: 'personal',
    name: `E2E Large Loan ${suffix}`,
    principal_paise: largePaise,
    annual_rate_pct: '10',
    tenure_months: 240,
    owner: E2E_NAME,
  });
  expect(loanResponse.ok(), await loanResponse.text()).toBeTruthy();
  const loan = (await loanResponse.json()) as { id: number };

  for (const width of [1440, 1024, 768, 390]) {
    await page.setViewportSize({ width, height: 900 });
    for (const path of ['/', '/assets', '/loans', `/loans/${loan.id}`]) {
      await page.goto(path);
      await expect(page.getByRole('heading').first()).toBeVisible();
      await expect(page.locator('.stat-card-value, .detail-big').first()).toBeVisible();
      await assertNoStatCardOverflow(page, `${width}px ${path}`);
    }
  }
});
