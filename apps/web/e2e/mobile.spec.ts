import {
  apiPost,
  assertNoHorizontalOverflow,
  E2E_EMAIL,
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
  await expect(bottomNav.getByRole('link', { name: 'Dashboard' })).toBeVisible();
  await expect(page.locator('.sidebar')).toBeHidden();
  await assertNoHorizontalOverflow(page, 'mobile dashboard');

  const mobileSearchButton = page.locator('.topbar').getByRole('button', { name: 'Search' });
  await expect(mobileSearchButton).toBeVisible();
  const searchBox = await mobileSearchButton.boundingBox();
  expect(searchBox?.width ?? 0).toBeGreaterThanOrEqual(44);
  expect(searchBox?.height ?? 0).toBeGreaterThanOrEqual(44);
  await mobileSearchButton.click();
  const searchDialog = page.getByRole('dialog', { name: 'Search Wealth Tracker' });
  await expect(searchDialog).toBeVisible();
  await page.keyboard.press('Escape');
  await expect(searchDialog).toBeHidden();

  await bottomNav.getByRole('link', { name: 'Assets' }).click();
  await expect(page.getByRole('heading', { name: 'Assets' })).toBeVisible();
  await expect(
    page.locator('.assets-mobile-list .mobile-card', { hasText: cashName }),
  ).toBeVisible();
  await expect(page.locator('.assets-table')).toBeHidden();
  await assertNoHorizontalOverflow(page, 'mobile assets');

  await bottomNav.getByRole('link', { name: 'Loans' }).click();
  await expect(page.getByRole('heading', { name: 'Loans' })).toBeVisible();
  await expect(page.locator('.loans-page .summary-cards')).toBeVisible();
  await expect(page.locator('.loans-page .summary-cards .stat-card')).toHaveCount(4);
  await expect(
    page.locator('.loans-page .summary-cards', { hasText: 'Weighted rate' }),
  ).toBeVisible();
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
  const paymentDialog = page.getByRole('dialog', {
    name: 'Record payment',
  });
  await expect(paymentDialog).toBeVisible();
  await expect(paymentDialog.getByRole('button', { name: 'EMI due' })).toBeVisible();
  await expect(paymentDialog.getByRole('button', { name: 'Partial / custom' })).toBeVisible();
  await expect(paymentDialog.getByRole('button', { name: 'Dated payment' })).toBeVisible();
  await page.keyboard.press('Escape');
  await expect(paymentDialog).toBeHidden();
  await expect(recordButton).toBeFocused();

  const moreButton = bottomNav.getByRole('button', { name: 'More' });
  await moreButton.click();
  const moreDialog = page.getByRole('dialog', { name: 'More' });
  await expect(moreDialog).toBeVisible();
  await expect(moreDialog.getByText(E2E_NAME, { exact: true })).toBeVisible();
  await expect(moreDialog.getByText(E2E_EMAIL, { exact: true })).toBeVisible();
  await expect(moreDialog.getByText('Household admin', { exact: true })).toBeVisible();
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
  await page.locator('.settings-card[href="/settings#owners"]').click();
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
test('mobile asset and loan detail overviews and focused panels fit 390px', async ({ page }) => {
  const suffix = uniqueSuffix();
  const assetName = `Mobile Detail Asset ${suffix}`;
  const loanName = `Mobile Detail Loan ${suffix}`;
  const assetResponse = await apiPost(page, '/api/v1/assets', {
    category: 'cash',
    name: assetName,
    invested_paise: 100_000,
    current_value_paise: 100_000,
    owner_allocations: { [E2E_NAME]: 100 },
  });
  expect(assetResponse.ok(), await assetResponse.text()).toBeTruthy();
  const asset = (await assetResponse.json()) as { id: number };
  const loanResponse = await apiPost(page, '/api/v1/loans', {
    type: 'personal',
    name: loanName,
    principal_paise: 100_000,
    annual_rate_pct: '10',
    tenure_months: 12,
    owner: E2E_NAME,
  });
  expect(loanResponse.ok(), await loanResponse.text()).toBeTruthy();
  const loan = (await loanResponse.json()) as { id: number };

  await page.goto(`/assets/${asset.id}`);
  await expect(page.getByRole('heading', { name: assetName, exact: true })).toBeVisible();
  await expect(page.locator('.detail-big')).toHaveText('₹1,000');
  await expect(page.locator('.detail-card')).toHaveCount(5);
  await assertNoHorizontalOverflow(page, 'mobile asset detail overview');
  await page.locator('.detail-card', { hasText: 'Asset details' }).click();
  await expect(page).toHaveURL(/#details$/);
  await expect(page.getByRole('heading', { name: 'Asset details' })).toBeVisible();
  await assertNoHorizontalOverflow(page, 'mobile asset details panel');
  await page.getByRole('link', { name: 'Asset overview' }).click();
  await expect(page).toHaveURL(new RegExp(`/assets/${asset.id}$`));
  await page.getByRole('button', { name: 'Edit asset' }).click();
  await expect(page.getByRole('heading', { name: 'Edit asset' })).toBeVisible();
  await expect(page.locator('.edit-form-section')).toHaveCount(4);
  await assertNoHorizontalOverflow(page, 'mobile asset edit panel');
  await page.getByRole('button', { name: 'Cancel' }).click();

  await page.goto(`/loans/${loan.id}`);
  await expect(page.getByRole('heading', { name: loanName, exact: true })).toBeVisible();
  await expect(page.locator('.detail-big')).toBeVisible();
  await expect(page.locator('.detail-card')).toHaveCount(7);
  await assertNoHorizontalOverflow(page, 'mobile loan detail overview');
  await page.locator('.detail-card', { hasText: 'Loan details' }).click();
  await expect(page).toHaveURL(/#details$/);
  await expect(page.getByRole('heading', { name: 'Loan details' })).toBeVisible();
  await assertNoHorizontalOverflow(page, 'mobile loan details panel');
  await page.getByRole('link', { name: 'Loan overview' }).click();
  await expect(page).toHaveURL(new RegExp(`/loans/${loan.id}$`));
});
