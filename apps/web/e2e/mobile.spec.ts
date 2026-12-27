import {
  apiPost,
  assertNoHorizontalOverflow,
  E2E_NAME,
  expect,
  expectNoPageDiagnostics,
  openFreshPage,
  test,
  uniqueSuffix,
} from './support';

test('login page has no horizontal overflow at 390px', async ({ browser }) => {
  const fresh = await openFreshPage(browser, {
    viewport: { width: 390, height: 844 },
    isMobile: true,
    hasTouch: true,
  });
  try {
    const page = fresh.page;
    await page.goto('/login');
    await expect(page.getByRole('heading', { name: 'Sign in' })).toBeVisible();
    await assertNoHorizontalOverflow(page, 'mobile login');
    expectNoPageDiagnostics(fresh.diagnostics, 'mobile login page');
  } finally {
    await fresh.close();
  }
});

test('mobile dashboard, bottom nav, cards, action menus and dialogs', async ({ page }) => {
  const suffix = uniqueSuffix();
  const cashName = `Mobile Cash ${suffix}`;
  const loanName = `Mobile Loan ${suffix}`;

  const assetResponse = await apiPost(page, '/api/v1/assets', {
    category: 'cash',
    name: cashName,
    invested_paise: 250_000,
    current_value_paise: 250_000,
    owner_allocations: { [E2E_NAME]: 100 },
  });
  expect(assetResponse.ok(), await assetResponse.text()).toBeTruthy();
  const loanResponse = await apiPost(page, '/api/v1/loans', {
    type: 'personal',
    name: loanName,
    principal_paise: 100_000,
    annual_rate_pct: '10',
    tenure_months: 12,
  });
  expect(loanResponse.ok(), await loanResponse.text()).toBeTruthy();

  await page.goto('/');
  await expect(page.getByRole('heading', { name: 'Dashboard' })).toBeVisible();
  const bottomNav = page.getByRole('navigation', { name: 'Primary' });
  await expect(bottomNav).toBeVisible();
  await expect(page.locator('.sidebar')).toBeHidden();
  await assertNoHorizontalOverflow(page, 'mobile dashboard');

  await bottomNav.getByRole('link', { name: 'Assets' }).click();
  await expect(page.getByRole('heading', { name: 'Assets' })).toBeVisible();
  await expect(
    page.locator('.assets-mobile-list .mobile-card', { hasText: cashName }),
  ).toBeVisible();
  await expect(page.locator('.assets-table')).toBeHidden();
  await assertNoHorizontalOverflow(page, 'mobile assets');

  await bottomNav.getByRole('link', { name: 'Loans' }).click();
  await expect(page.getByRole('heading', { name: 'Loans' })).toBeVisible();
  await expect(
    page.locator('.loans-mobile-list .mobile-card', { hasText: loanName }),
  ).toBeVisible();
  await expect(page.locator('.loans-table')).toBeHidden();
  await assertNoHorizontalOverflow(page, 'mobile loans');

  const recordButton = page.getByRole('button', {
    name: `Record payment for ${loanName}`,
  });
  await expect(recordButton).toBeVisible();
  await recordButton.click();
  const paymentMenu = page.getByRole('menu', {
    name: `Record payment for ${loanName}`,
  });
  await expect(paymentMenu).toBeVisible();
  await expect(paymentMenu.getByRole('menuitem', { name: 'Mark as paid' })).toBeVisible();
  await page.keyboard.press('Escape');
  await expect(paymentMenu).toBeHidden();
  await expect(recordButton).toBeFocused();

  const moreButton = bottomNav.getByRole('button', { name: 'More' });
  await moreButton.click();
  const moreDialog = page.getByRole('dialog', { name: 'More' });
  await expect(moreDialog).toBeVisible();
  await expect(moreDialog.getByRole('link', { name: 'Add asset' })).toBeVisible();
  await expect(moreDialog.getByRole('link', { name: 'Add loan' })).toBeVisible();
  await assertNoHorizontalOverflow(page, 'mobile More dialog');
  await page.keyboard.press('Escape');
  await expect(moreDialog).toBeHidden();
  await expect(moreButton).toBeFocused();

  await bottomNav.getByRole('link', { name: 'Assets' }).click();
  await expect(page.getByRole('heading', { name: 'Assets' })).toBeVisible();
  await page.locator('.assets-mobile-list .mobile-card', { hasText: cashName }).click();
  await expect(page.getByRole('heading', { name: cashName })).toBeVisible();
  await assertNoHorizontalOverflow(page, 'mobile asset detail');
});
test('mobile settings overview and backup workspace have no horizontal overflow', async ({
  page,
}) => {
  await page.goto('/settings');
  await expect(page.getByRole('heading', { name: 'Settings' })).toBeVisible();
  await expect(page.locator('.settings-card')).toHaveCount(10);
  await assertNoHorizontalOverflow(page, 'mobile settings overview');
  await page.locator('.settings-card', { hasText: 'Family members' }).click();
  await expect(page).toHaveURL(/\/settings#owners$/);
  await expect(page.locator('#owners')).toBeVisible();
  await assertNoHorizontalOverflow(page, 'mobile settings panel');
  await page.getByRole('link', { name: 'All settings' }).click();

  await page.goto('/settings#import-export');
  await expect(page.getByRole('heading', { name: 'Settings' })).toBeVisible();
  const card = page.locator('.full-backup-card');
  await expect(
    card.getByRole('heading', { name: 'Full backup (with images & documents)' }),
  ).toBeVisible();
  await expect(card.getByRole('button', { name: 'Download full backup' })).toBeVisible();
  await expect(
    page.locator('.backup-choice').getByRole('button', { name: 'Download JSON backup' }),
  ).toBeVisible();
  await card.scrollIntoViewIfNeeded();
  await assertNoHorizontalOverflow(page, 'mobile full backup card');

  const section = page.locator('#import-export');
  await section.getByRole('tab', { name: /Restore/ }).click();
  await expect(page.locator('#full-restore-file')).toBeAttached();
  await expect(page.locator('#full-restore-confirm')).toBeVisible();
  await expect(page.locator('#full-restore-password')).toBeVisible();
  await expect(page.locator('#import-file')).toBeAttached();
  await assertNoHorizontalOverflow(page, 'mobile restore tab');

  await section.getByRole('tab', { name: /CSV tools/ }).click();
  await expect(page.locator('#csv-import-module')).toBeVisible();
  await expect(page.locator('#csv-export-module')).toBeVisible();
  await assertNoHorizontalOverflow(page, 'mobile CSV tools tab');
});
