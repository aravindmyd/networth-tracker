import {
  apiPost,
  assertNoStatCardOverflow,
  BASE_URL,
  E2E_NAME,
  expect,
  getCsrfToken,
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

test('desktop sidebar groups, single search control and scoped chip visibility', async ({
  page,
}) => {
  const suffix = uniqueSuffix();
  const viewName = `Scope View ${suffix}`;
  const loanName = `Scope Loan ${suffix}`;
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
  const viewResponse = await apiPost(page, '/api/v1/views', {
    name: viewName,
    members: [E2E_NAME],
  });
  expect(viewResponse.ok(), await viewResponse.text()).toBeTruthy();
  const view = (await viewResponse.json()) as { id: number };

  try {
    await page.goto('/');
    await expect(page.getByRole('heading', { name: 'Dashboard' })).toBeVisible();
    const sidebar = page.locator('.sidebar');
    await expect(sidebar).toBeVisible();
    const nav = sidebar.getByRole('navigation', { name: 'Main' });
    const expectedGroups = {
      Home: ['Dashboard'],
      Wealth: ['Assets', 'Loans', 'Insurance', 'Businesses'],
      Records: ['History', 'Activity', 'Notifications'],
      Household: ['Members', 'Views', 'Settings'],
    };
    for (const [groupName, labels] of Object.entries(expectedGroups)) {
      const group = nav.getByRole('group', { name: groupName });
      await expect(group).toBeVisible();
      for (const label of labels) {
        await expect(group.getByRole('link', { name: label, exact: true })).toBeVisible();
      }
    }
    await expect(nav.getByRole('link', { name: 'Activity', exact: true })).toHaveAttribute(
      'href',
      '/history?tab=activity',
    );
    await expect(nav.getByRole('link', { name: 'Members', exact: true })).toHaveAttribute(
      'href',
      '/settings#members',
    );
    await expect(nav.getByRole('link', { name: 'Views', exact: true })).toHaveAttribute(
      'href',
      '/settings#views',
    );

    await nav.getByRole('link', { name: 'Assets', exact: true }).click();
    await expect(page.getByRole('heading', { name: 'Assets' })).toBeVisible();
    await expect(nav.getByRole('link', { name: 'Assets', exact: true })).toHaveAttribute(
      'aria-current',
      'page',
    );

    const visibleSearchControls = await page
      .locator('.topbar-search, .topbar-search-mobile')
      .evaluateAll(
        (elements) => elements.filter((element) => element.getClientRects().length > 0).length,
      );
    expect(visibleSearchControls).toBe(1);
    await expect(page.locator('.topbar-search')).toBeVisible();
    await page.locator('.topbar-search').click();
    const palette = page.getByRole('dialog', { name: 'Search Wealth Tracker' });
    await expect(palette).toBeVisible();
    await page.keyboard.press('Escape');
    await expect(palette).toBeHidden();

    const chip = page.locator('.owner-scope-tag');
    await expect(chip).toBeVisible();
    await expect(chip).toHaveText('Household-wide');

    await nav.getByRole('link', { name: 'Settings', exact: true }).click();
    await expect(page.getByRole('heading', { name: 'Settings' })).toBeVisible();
    await expect(chip).toHaveCount(0);
    await expect(page.locator('.scope-banner')).toHaveCount(0);

    await page.getByLabel('Household view').selectOption({ label: viewName });
    await expect(chip).toHaveCount(0);
    await expect(page.locator('.scope-banner')).toHaveCount(0);

    await page.goto(`/loans/${loan.id}`);
    await expect(page.getByRole('heading', { name: loanName, exact: true })).toBeVisible();
    await expect(chip).toHaveCount(0);
    await expect(page.locator('.scope-banner')).toHaveCount(0);

    await page.goto('/assets');
    await expect(page.getByRole('heading', { name: 'Assets' })).toBeVisible();
    await expect(chip).toHaveCount(0);
    await expect(page.locator('.scope-banner')).toBeVisible();
    await expect(page.locator('.scope-banner-badge')).toHaveText(
      `Viewing: ${viewName} combined`,
    );
    await page.locator('.scope-banner-reset').click();
    await expect(chip).toBeVisible();

    await nav.getByRole('link', { name: 'Views', exact: true }).click();
    await expect(page).toHaveURL(/\/settings#views$/);
    await expect(nav.getByRole('link', { name: 'Views', exact: true })).toHaveAttribute(
      'aria-current',
      'page',
    );
    await expect(nav.getByRole('link', { name: 'Settings', exact: true })).not.toHaveAttribute(
      'aria-current',
      'page',
    );
    await nav.getByRole('link', { name: 'Members', exact: true }).click();
    await expect(page).toHaveURL(/\/settings#members$/);
    await expect(nav.getByRole('link', { name: 'Members', exact: true })).toHaveAttribute(
      'aria-current',
      'page',
    );
    await nav.getByRole('link', { name: 'Activity', exact: true }).click();
    await expect(page).toHaveURL(/\/history\?tab=activity$/);
    await expect(nav.getByRole('link', { name: 'Activity', exact: true })).toHaveAttribute(
      'aria-current',
      'page',
    );
    await expect(nav.getByRole('link', { name: 'History', exact: true })).not.toHaveAttribute(
      'aria-current',
      'page',
    );
  } finally {
    const csrf = await getCsrfToken(page);
    const removedView = await page.request.delete(`${BASE_URL}/api/v1/views/${view.id}`, {
      headers: { 'X-CSRF-Token': csrf },
    });
    expect(removedView.ok(), await removedView.text()).toBeTruthy();
    const removedLoan = await page.request.delete(`${BASE_URL}/api/v1/loans/${loan.id}`, {
      headers: { 'X-CSRF-Token': csrf },
    });
    expect(removedLoan.ok(), await removedLoan.text()).toBeTruthy();
  }
});

test('summary money values and labels never clip at 1440 to 390px', async ({ page }) => {
  const suffix = uniqueSuffix();
  // Max-safe asset value (₹9,00,71,99,25,47,409.91): large enough to wrap both
  // stat-card values and detail-big figures at 390px.
  const assetPaise = 9_007_199_254_740_991;
  const loanPaise = 3_500_000_000_000_000;
  const assetResponse = await apiPost(page, '/api/v1/assets', {
    category: 'cash',
    name: `E2E Large Cash ${suffix}`,
    invested_paise: assetPaise,
    current_value_paise: assetPaise,
    owner_allocations: { [E2E_NAME]: 100 },
  });
  expect(assetResponse.ok(), await assetResponse.text()).toBeTruthy();
  const asset = (await assetResponse.json()) as { id: number };
  const loanResponse = await apiPost(page, '/api/v1/loans', {
    type: 'personal',
    name: `E2E Large Loan ${suffix}`,
    principal_paise: loanPaise,
    annual_rate_pct: '10',
    tenure_months: 240,
    owner: E2E_NAME,
  });
  expect(loanResponse.ok(), await loanResponse.text()).toBeTruthy();
  const loan = (await loanResponse.json()) as { id: number };

  const wraps = (selector: string) =>
    page.evaluate((sel) => {
      const elements = [...document.querySelectorAll<HTMLElement>(sel)].filter(
        (element) => element.getClientRects().length > 0,
      );
      return elements.some((element) => {
        const lineHeight = parseFloat(getComputedStyle(element).lineHeight);
        return (
          lineHeight > 0 &&
          element.getBoundingClientRect().height > lineHeight * 1.5
        );
      });
    }, selector);

  try {
    for (const width of [1440, 1050, 1044, 1030, 1025, 1024, 768, 390]) {
      await page.setViewportSize({ width, height: 900 });
      for (const path of ['/', '/assets', '/loans', '/goals', `/assets/${asset.id}`, `/loans/${loan.id}`]) {
        await page.goto(path);
        await expect(page.getByRole('heading').first()).toBeVisible();
        await expect(page.locator('.stat-card-value, .detail-big').first()).toBeVisible();
        await assertNoStatCardOverflow(page, `${width}px ${path}`);
        if (width === 390) {
          if (path === '/' || path === '/assets' || path === '/loans') {
            await expect.poll(() => wraps('.stat-card-value'), `${path} wraps stat value`).toBe(true);
          }
          if (path === `/assets/${asset.id}` || path === `/loans/${loan.id}`) {
            await expect.poll(() => wraps('.detail-big'), `${path} wraps detail-big`).toBe(true);
          }
        }
      }
    }
  } finally {
    const csrf = await getCsrfToken(page);
    const archive = await page.request.patch(`${BASE_URL}/api/v1/assets/${asset.id}`, {
      headers: { 'X-CSRF-Token': csrf },
      data: { status: 'archived' },
    });
    expect(archive.ok(), await archive.text()).toBeTruthy();
    const removeLoan = await page.request.delete(`${BASE_URL}/api/v1/loans/${loan.id}`, {
      headers: { 'X-CSRF-Token': csrf },
    });
    expect(removeLoan.ok(), await removeLoan.text()).toBeTruthy();
  }
});
