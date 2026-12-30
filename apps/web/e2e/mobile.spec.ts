import {
  AUTH_STATE_PATH,
  apiGetJson,
  apiPost,
  assertNoHorizontalOverflow,
  BASE_URL,
  E2E_EMAIL,
  E2E_NAME,
  expect,
  expectNoPageDiagnostics,
  expectRowMenuActions,
  getCsrfToken,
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

test('mobile header keeps household selector readable with one search control at 390px', async ({
  page,
}) => {
  await page.goto('/');
  await expect(page.getByRole('heading', { name: 'Dashboard' })).toBeVisible();
  const viewName = `Long Family View ${uniqueSuffix()}`;
  const viewResponse = await apiPost(page, '/api/v1/views', {
    name: viewName,
    members: [E2E_NAME],
  });
  expect(viewResponse.ok(), await viewResponse.text()).toBeTruthy();
  const view = (await viewResponse.json()) as { id: number };
  try {
    await page.reload();
    const select = page.getByLabel('Household view');
    await expect(select).toBeVisible();
    await select.selectOption({ label: viewName });
    await expect(select).toHaveValue(`view:${view.id}`);

    const metrics = await select.evaluate((element) => {
      const selectEl = element as HTMLSelectElement;
      const style = getComputedStyle(selectEl);
      const canvas = document.createElement('canvas');
      const context = canvas.getContext('2d')!;
      context.font = `${style.fontWeight} ${style.fontSize} ${style.fontFamily}`;
      const label = selectEl.options[selectEl.selectedIndex]?.text ?? '';
      const textWidth = context.measureText(label).width;
      const rect = selectEl.getBoundingClientRect();
      return {
        label,
        clientWidth: selectEl.clientWidth,
        scrollWidth: selectEl.scrollWidth,
        contentWidth:
          selectEl.clientWidth -
          parseFloat(style.paddingLeft) -
          parseFloat(style.paddingRight),
        textWidth,
        width: rect.width,
        top: rect.top,
      };
    });
    expect(metrics.label).toBe(viewName);
    expect(metrics.scrollWidth).toBeLessThanOrEqual(metrics.clientWidth + 1);
    expect(metrics.contentWidth).toBeGreaterThanOrEqual(metrics.textWidth - 1);
    expect(metrics.width).toBeGreaterThanOrEqual(300);

    const headerBox = await page.locator('.topbar').boundingBox();
    const brandBox = await page.locator('.topbar-brand').boundingBox();
    expect(headerBox?.height ?? 0).toBeGreaterThanOrEqual(88);
    expect(metrics.top).toBeGreaterThanOrEqual((brandBox?.y ?? 0) + (brandBox?.height ?? 0));

    const visibleSearchControls = await page
      .locator('.topbar-search, .topbar-search-mobile')
      .evaluateAll(
        (elements) => elements.filter((element) => element.getClientRects().length > 0).length,
      );
    expect(visibleSearchControls).toBe(1);
    const notifButton = page.getByRole('button', { name: /^Notifications/ });
    await expect(notifButton).toBeVisible();
    const headerBottom = await page
      .locator('.topbar')
      .evaluate((element) => element.getBoundingClientRect().bottom);
    await notifButton.click();
    const notifPanel = page.getByRole('dialog', { name: 'Notifications' });
    await expect(notifPanel).toBeVisible();
    const panelBox = await notifPanel.boundingBox();
    expect(panelBox?.y ?? 0).toBeGreaterThanOrEqual(headerBottom);
    await page.keyboard.press('Escape');
    await expect(notifPanel).toBeHidden();
    const accountButton = page.getByRole('button', { name: 'Account menu' });
    await expect(accountButton).toBeVisible();
    const accountBox = await accountButton.boundingBox();
    expect(accountBox?.width ?? 0).toBeGreaterThanOrEqual(40);
    expect(accountBox?.height ?? 0).toBeGreaterThanOrEqual(40);
    await assertNoHorizontalOverflow(page, 'mobile header with active view');
  } finally {
    const csrf = await getCsrfToken(page);
    const removed = await page.request.delete(`${BASE_URL}/api/v1/views/${view.id}`, {
      headers: { 'X-CSRF-Token': csrf },
    });
    expect(removed.ok(), await removed.text()).toBeTruthy();
  }
});

test('PWA metadata and simulated safe areas keep chrome clear of notches', async ({ page }) => {
  await page.goto('/assets');
  await expect(page.getByRole('heading', { name: 'Assets' })).toBeVisible();

  await expect(page.locator('meta[name="viewport"]')).toHaveAttribute(
    'content',
    /viewport-fit=cover/,
  );
  await expect(page.locator('meta[name="apple-mobile-web-app-capable"]')).toHaveAttribute(
    'content',
    'yes',
  );
  await expect(
    page.locator('meta[name="apple-mobile-web-app-status-bar-style"]'),
  ).toHaveAttribute('content', 'default');
  await expect(page.locator('meta[name="theme-color"]')).toHaveAttribute('content', '#FFFFFF');
  await expect(page.locator('link[rel="manifest"]')).toHaveAttribute(
    'href',
    /manifest\.webmanifest$/,
  );

  const client = await page.context().newCDPSession(page);
  const setInsets = (insets: {
    top: number;
    bottom: number;
    left: number;
    right: number;
  }) => client.send('Emulation.setSafeAreaInsetsOverride', { insets });
  const measureLayout = () =>
    page.evaluate(() => {
      const measure = (selector: string) => {
        const element = document.querySelector<HTMLElement>(selector);
        if (!element) return null;
        const box = element.getBoundingClientRect();
        const style = getComputedStyle(element);
        return {
          top: box.top,
          right: box.right,
          bottom: box.bottom,
          height: box.height,
          paddingTop: parseFloat(style.paddingTop),
          paddingRight: parseFloat(style.paddingRight),
          paddingBottom: parseFloat(style.paddingBottom),
          paddingLeft: parseFloat(style.paddingLeft),
        };
      };
      return {
        viewportHeight: window.innerHeight,
        viewportWidth: window.innerWidth,
        topbar: measure('.topbar'),
        brand: measure('.topbar-brand'),
        page: measure('.page'),
        mnav: measure('.mnav'),
        mnavItem: measure('.mnav-item'),
        fab: measure('.fab'),
      };
    });

  try {
    await setInsets({ top: 0, bottom: 0, left: 0, right: 0 });
    const baseline = await measureLayout();
    expect(baseline.viewportWidth).toBe(390);
    expect(baseline.topbar?.paddingTop).toBe(8);
    expect(baseline.topbar?.height).toBe(105);
    expect(baseline.page?.paddingLeft).toBe(16);
    expect(baseline.page?.paddingRight).toBe(16);
    expect(baseline.mnav?.paddingBottom).toBe(5);
    expect(baseline.mnav?.paddingLeft).toBe(8);
    expect(baseline.mnav?.paddingRight).toBe(8);

    await setInsets({ top: 47, bottom: 34, left: 0, right: 0 });
    const layout = await measureLayout();
    expect(layout.topbar).not.toBeNull();
    expect(layout.brand).not.toBeNull();
    expect(layout.page).not.toBeNull();
    expect(layout.mnav).not.toBeNull();
    expect(layout.mnavItem).not.toBeNull();
    expect(layout.fab).not.toBeNull();

    expect(layout.topbar?.paddingTop).toBe(55);
    expect(layout.topbar?.height).toBe(152);
    expect(layout.brand?.top ?? 0).toBeGreaterThanOrEqual(47);
    expect(layout.page?.paddingLeft).toBe(16);
    expect(layout.page?.paddingRight).toBe(16);
    expect(layout.mnav?.paddingBottom).toBe(39);
    expect(layout.mnav?.bottom).toBe(layout.viewportHeight);
    expect(layout.mnavItem?.bottom ?? 0).toBeLessThanOrEqual(layout.viewportHeight - 34);
    expect(layout.fab?.right ?? layout.viewportWidth).toBeLessThanOrEqual(layout.viewportWidth);
    expect(layout.fab?.bottom ?? layout.viewportHeight).toBeLessThanOrEqual(
      layout.mnav?.top ?? layout.viewportHeight,
    );
    await assertNoHorizontalOverflow(page, 'mobile safe-area assets');

    await page.setViewportSize({ width: 844, height: 390 });
    await setInsets({ top: 0, bottom: 21, left: 47, right: 47 });
    const landscape = await measureLayout();
    expect(landscape.viewportWidth).toBe(844);
    expect(landscape.viewportHeight).toBe(390);
    expect(landscape.topbar?.height).toBe(56);
    expect(landscape.topbar?.paddingLeft).toBe(47);
    expect(landscape.topbar?.paddingRight).toBe(47);
    expect(landscape.page?.paddingLeft).toBe(47);
    expect(landscape.page?.paddingRight).toBe(47);
    expect(landscape.mnav?.paddingLeft).toBe(47);
    expect(landscape.mnav?.paddingRight).toBe(47);
    expect(landscape.mnav?.paddingBottom).toBe(26);
    expect(landscape.mnav?.bottom).toBe(390);
    expect(844 - (landscape.fab?.right ?? 0)).toBe(47);
    expect(390 - (landscape.fab?.bottom ?? 0)).toBe(97);
    expect(landscape.fab?.bottom ?? 390).toBeLessThanOrEqual(landscape.mnav?.top ?? 390);
    await assertNoHorizontalOverflow(page, 'mobile landscape safe-area assets');
  } finally {
    await page.setViewportSize({ width: 390, height: 844 }).catch(() => undefined);
    await setInsets({ top: 0, bottom: 0, left: 0, right: 0 }).catch(() => undefined);
  }
});

test('offline banner shares the top safe inset with the sticky topbar', async ({ page }) => {
  await page.goto('/assets');
  await expect(page.getByRole('heading', { name: 'Assets' })).toBeVisible();
  await page.waitForLoadState('networkidle');

  const client = await page.context().newCDPSession(page);
  await client.send('Emulation.setSafeAreaInsetsOverride', {
    insets: { top: 47, bottom: 34, left: 0, right: 0 },
  });
  const waitForNoticeHeight = () =>
    page.waitForFunction(() => {
      const notices = document.querySelector<HTMLElement>('.app-notices');
      if (!notices) return false;
      return (
        document.documentElement.style.getPropertyValue('--app-notices-height') ===
        `${Math.ceil(notices.getBoundingClientRect().height)}px`
      );
    });
  try {
    await page.context().setOffline(true);
    await page.evaluate(() => window.dispatchEvent(new Event('wt:network-error')));
    const banner = page.locator('.offline-banner');
    await expect(banner).toBeVisible();
    await expect(banner).toContainText('Offline or server unreachable');
    await waitForNoticeHeight();

    const measure = () =>
      page.evaluate(() => {
        const read = (selector: string) => {
          const element = document.querySelector<HTMLElement>(selector);
          if (!element) return null;
          const box = element.getBoundingClientRect();
          const style = getComputedStyle(element);
          return {
            top: box.top,
            bottom: box.bottom,
            height: box.height,
            paddingTop: parseFloat(style.paddingTop),
            position: style.position,
          };
        };
        return {
          viewportHeight: window.innerHeight,
          viewportWidth: window.innerWidth,
          banner: read('.offline-banner'),
          notices: read('.app-notices'),
          topbar: read('.topbar'),
          brand: read('.topbar-brand'),
          sidebar: read('.sidebar'),
        };
      });

    const assertSharedInset = async (
      label: string,
      expectedTopbarHeight: number,
      expectedTopbarPaddingTop: number,
    ) => {
      const metrics = await measure();
      expect(metrics.banner, `${label}: banner`).not.toBeNull();
      expect(metrics.notices, `${label}: notice stack`).not.toBeNull();
      expect(metrics.topbar, `${label}: topbar`).not.toBeNull();
      expect(metrics.brand, `${label}: brand`).not.toBeNull();
      expect(metrics.banner?.paddingTop).toBe(55);
      expect(metrics.topbar?.paddingTop).toBe(expectedTopbarPaddingTop);
      expect(metrics.topbar?.height).toBe(expectedTopbarHeight);
      expect(metrics.topbar?.position).toBe('sticky');
      const noticesBottom = metrics.notices?.bottom ?? 0;
      expect(metrics.topbar?.top ?? -1).toBeGreaterThanOrEqual(noticesBottom - 1.5);
      expect(Math.abs((metrics.topbar?.top ?? 0) - noticesBottom)).toBeLessThan(2);
      expect(metrics.topbar?.top ?? -1).toBeGreaterThanOrEqual(-1);
      expect(metrics.topbar?.bottom ?? 0).toBeLessThanOrEqual(metrics.viewportHeight);
      expect((metrics.brand?.top ?? 0) - (metrics.topbar?.top ?? 0)).toBeLessThan(30);
      await assertNoHorizontalOverflow(page, label);
      return metrics;
    };

    await assertSharedInset('mobile offline notice', 105, 8);

    await page.evaluate(() => {
      const spacer = document.createElement('div');
      spacer.style.height = '1600px';
      document.querySelector('main')?.appendChild(spacer);
      window.scrollTo(0, 700);
    });
    await page.waitForFunction(() => window.scrollY > 500);
    await page.waitForTimeout(100);
    const scrolled = await assertSharedInset('mobile offline notice scrolled', 105, 8);
    expect(scrolled.topbar?.top ?? -1).toBeGreaterThanOrEqual(
      (scrolled.banner?.bottom ?? 0) - 1.5,
    );

    await page.setViewportSize({ width: 1440, height: 1000 });
    await waitForNoticeHeight();
    const desktop = await assertSharedInset('desktop offline notice', 56, 0);
    expect(desktop.sidebar).not.toBeNull();
    expect(desktop.sidebar?.paddingTop).toBe(18);
    expect(desktop.sidebar?.top ?? -1).toBeGreaterThanOrEqual(
      (desktop.notices?.bottom ?? 0) - 1.5,
    );
  } finally {
    await page.context().setOffline(false).catch(() => undefined);
    await page.evaluate(() => window.dispatchEvent(new Event('online'))).catch(() => undefined);
    await client
      .send('Emulation.setSafeAreaInsetsOverride', {
        insets: { top: 0, bottom: 0, left: 0, right: 0 },
      })
      .catch(() => undefined);
  }
});

test('Android back returns from detail pages to their lists', async ({ page }) => {
  const suffix = uniqueSuffix();
  const assetName = `Back Asset ${suffix}`;
  const loanName = `Back Loan ${suffix}`;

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
  });
  expect(loanResponse.ok(), await loanResponse.text()).toBeTruthy();
  const loan = (await loanResponse.json()) as { id: number };

  await page.goto('/assets');
  await expect(page.getByRole('heading', { name: 'Assets' })).toBeVisible();
  await page.locator('.assets-mobile-list .mobile-card', { hasText: assetName }).click();
  await expect(page).toHaveURL(new RegExp(`/assets/${asset.id}$`));
  await expect(page.getByRole('heading', { name: assetName, exact: true })).toBeVisible();

  await page.goBack();
  await expect(page).toHaveURL(/\/assets$/);
  await expect(page.getByRole('heading', { name: 'Assets' })).toBeVisible();

  await page.goto('/loans');
  await expect(page.getByRole('heading', { name: 'Loans' })).toBeVisible();
  await page.locator('.loans-mobile-list a.mobile-card-row', { hasText: loanName }).click();
  await expect(page).toHaveURL(new RegExp(`/loans/${loan.id}$`));
  await expect(page.getByRole('heading', { name: loanName, exact: true })).toBeVisible();

  await page.goBack();
  await expect(page).toHaveURL(/\/loans$/);
  await expect(page.getByRole('heading', { name: 'Loans' })).toBeVisible();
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
  await expect(bottomNav.getByRole('link', { name: 'Home' })).toBeVisible();
  await expect(bottomNav.getByRole('link', { name: 'Wealth' })).toBeVisible();
  await expect(bottomNav.getByRole('button', { name: 'Add', exact: true })).toBeVisible();
  await expect(bottomNav.getByRole('link', { name: 'Activity' })).toBeVisible();
  await expect(bottomNav.getByRole('button', { name: 'More' })).toBeVisible();
  await expect(bottomNav.getByRole('link', { name: 'Insurance' })).toHaveCount(0);
  const navWidths = await bottomNav
    .locator('.mnav-item')
    .evaluateAll((items) => items.map((item) => item.getBoundingClientRect().width));
  expect(navWidths).toHaveLength(5);
  expect(navWidths[2]).toBeGreaterThan(60);
  for (const width of navWidths) {
    expect(Math.abs(width - navWidths[2])).toBeLessThanOrEqual(1);
  }
  await expect(page.locator('.sidebar')).toBeHidden();
  await expect(page.locator('.dash-stats > .stat-card')).toHaveCount(5);
  await expect(page.locator('.stat-card-networth .stat-card-value')).toBeVisible();
  await expect(page.locator('.attention-card')).toBeVisible();
  await expect(page.getByRole('heading', { name: 'Coming up' })).toHaveCount(0);
  await expect(page.getByRole('heading', { name: 'Recent activity' })).toHaveCount(0);
  const dashboardOrder = await page.evaluate(() => {
    const top = (selector: string) =>
      document.querySelector<HTMLElement>(selector)?.getBoundingClientRect().top ?? -1;
    return {
      stats: top('.dash-stats'),
      allocation: top('.allocation-card'),
      attention: top('.attention-card'),
    };
  });
  expect(dashboardOrder.stats).toBeGreaterThanOrEqual(0);
  expect(dashboardOrder.stats).toBeLessThan(dashboardOrder.allocation);
  expect(dashboardOrder.allocation).toBeLessThan(dashboardOrder.attention);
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

  await bottomNav.getByRole('link', { name: 'Wealth' }).click();
  await expect(page.getByRole('heading', { name: 'Assets' })).toBeVisible();
  const mobileAssetCard = page.locator('.assets-mobile-list .mobile-card', {
    hasText: cashName,
  });
  await expect(mobileAssetCard).toBeVisible();
  await expect(page.locator('.assets-table')).toBeHidden();
  await expectRowMenuActions(
    page,
    mobileAssetCard.getByRole('button', { name: `Actions for ${cashName}` }),
    ['View details', 'Edit asset', 'Media & documents'],
    'Mobile assets card menu',
  );
  await assertNoHorizontalOverflow(page, 'mobile assets');

  const moreButton = bottomNav.getByRole('button', { name: 'More' });
  await moreButton.click();
  const moreDialog = page.getByRole('dialog', { name: 'More' });
  await expect(moreDialog).toBeVisible();
  for (const label of [
    'Loans',
    'Insurance',
    'Businesses',
    'History',
    'Notifications',
    'Members',
    'Views',
    'Settings',
  ]) {
    await expect(moreDialog.getByRole('link', { name: label, exact: true })).toBeVisible();
  }
  await expect(moreDialog.getByRole('link', { name: /Agent access/ })).toBeVisible();
  await expect(moreDialog.getByRole('link', { name: 'Add asset' })).toHaveCount(0);
  await assertNoHorizontalOverflow(page, 'mobile More dialog');
  await moreDialog.getByRole('link', { name: 'Loans', exact: true }).click();
  await expect(moreDialog).toBeHidden();
  await expect(page.getByRole('heading', { name: 'Loans' })).toBeVisible();
  await expect(page.locator('.loans-page .summary-cards')).toBeVisible();
  await expect(page.locator('.loans-page .summary-cards .stat-card')).toHaveCount(4);
  await expect(
    page.locator('.loans-page .summary-cards', { hasText: 'Weighted rate' }),
  ).toBeVisible();
  const mobileLoanCard = page.locator('.loans-mobile-list .mobile-card', { hasText: loanName });
  await expect(mobileLoanCard).toBeVisible();
  await expect(page.locator('.loans-table')).toBeHidden();
  await expectRowMenuActions(
    page,
    mobileLoanCard.getByRole('button', { name: `Actions for ${loanName}` }),
    ['View details', 'View payment history'],
    'Mobile loans card menu',
  );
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
  const paymentTypes = paymentDialog.getByRole('group', { name: 'Payment type' });
  await expect(paymentTypes.getByRole('button')).toHaveCount(2);
  await expect(paymentTypes.getByRole('button', { name: /^Scheduled EMI / })).toBeVisible();
  await expect(paymentTypes.getByRole('button', { name: 'Custom payment' })).toBeVisible();
  await expect(paymentTypes.getByRole('button', { name: 'Dated payment' })).toHaveCount(0);
  await expect(paymentDialog.locator('#dialog-payment-emi-date')).toBeVisible();
  await paymentTypes.getByRole('button', { name: 'Custom payment' }).click();
  await expect(paymentDialog.locator('#dialog-payment-amount')).toBeVisible();
  await expect(paymentDialog.locator('#dialog-payment-date')).toBeVisible();
  await paymentDialog.getByText('Customize principal / interest split').click();
  await expect(paymentDialog.locator('#dialog-payment-principal')).toBeVisible();
  await assertNoHorizontalOverflow(page, 'mobile loan payment modal');
  await page.keyboard.press('Escape');
  await expect(paymentDialog).toBeHidden();
  await expect(recordButton).toBeFocused();

  const addButton = bottomNav.getByRole('button', { name: 'Add', exact: true });
  await addButton.click();
  const addDialog = page.getByRole('dialog', { name: 'Add new' });
  await expect(addDialog).toBeVisible();
  for (const label of [
    'Add asset',
    'Add loan',
    'Add policy',
    'Add snapshot',
    'Add business',
  ]) {
    await expect(addDialog.getByRole('link', { name: label })).toBeVisible();
  }
  await assertNoHorizontalOverflow(page, 'mobile Add dialog');
  await page.keyboard.press('Escape');
  await expect(addDialog).toBeHidden();
  await expect(addButton).toBeFocused();
  await addButton.click();
  await expect(addDialog).toBeVisible();
  await addDialog.getByRole('link', { name: 'Add asset' }).click();
  await expect(addDialog).toBeHidden();
  const assetFormDialog = page.getByRole('dialog', { name: 'Add asset' });
  await expect(assetFormDialog).toBeVisible();
  await page.keyboard.press('Escape');
  await expect(assetFormDialog).toBeHidden();
  await expect(page).toHaveURL(/\/assets$/);
  await expect(page.getByRole('heading', { name: 'Assets' })).toBeVisible();

  await moreButton.click();
  await expect(moreDialog).toBeVisible();
  await expect(moreDialog.getByText(E2E_NAME, { exact: true })).toBeVisible();
  await expect(moreDialog.getByText(E2E_EMAIL, { exact: true })).toBeVisible();
  await expect(moreDialog.getByText('Household admin', { exact: true })).toBeVisible();
  await page.keyboard.press('Escape');
  await expect(moreDialog).toBeHidden();
  await expect(moreButton).toBeFocused();
  await moreButton.click();
  await moreDialog.getByRole('link', { name: 'Insurance', exact: true }).click();
  await expect(moreDialog).toBeHidden();
  await expect(page.getByRole('heading', { name: 'Insurance' })).toBeVisible();
  await assertNoHorizontalOverflow(page, 'mobile insurance');

  await bottomNav.getByRole('link', { name: 'Activity' }).click();
  await expect(page).toHaveURL(/\/history\?tab=activity$/);
  await expect(page.getByRole('heading', { name: 'History' })).toBeVisible();
  await expect(bottomNav.getByRole('link', { name: 'Activity' })).toHaveAttribute(
    'aria-current',
    'page',
  );

  await bottomNav.getByRole('link', { name: 'Wealth' }).click();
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
  await expect(page.locator('.settings-accordion-trigger')).toHaveCount(13);
  await expect(page.getByLabel('Search settings')).toBeVisible();
  await assertNoHorizontalOverflow(page, 'mobile settings overview');
  await page.locator('#settings-trigger-owners').click();
  await expect(page).toHaveURL(/\/settings#owners$/);
  await expect(page.locator('#owners')).toBeVisible();
  await expect(page.locator('#settings-trigger-owners')).toHaveAttribute(
    'aria-expanded',
    'true',
  );
  await assertNoHorizontalOverflow(page, 'mobile settings panel');

  await page.goto('/settings#import-export');
  await expect(page.getByRole('heading', { name: 'Settings' })).toBeVisible();
  await expect(page.locator('#import-export')).toBeVisible();
  await expect(page.locator('#settings-trigger-import-export')).toHaveAttribute(
    'aria-expanded',
    'true',
  );
  await assertNoHorizontalOverflow(page, 'mobile settings deep link');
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

test('mobile settings search filters sections and accordion opens with keyboard', async ({
  page,
}) => {
  await page.goto('/settings');
  await expect(page.getByRole('heading', { name: 'Settings' })).toBeVisible();
  const search = page.getByLabel('Search settings');
  await expect(page.locator('.settings-accordion-trigger')).toHaveCount(13);

  const controlledPanels = await page
    .locator('.settings-accordion-trigger')
    .evaluateAll((triggers) =>
      triggers.map((trigger) => {
        const controlledId = trigger.getAttribute('aria-controls');
        return {
          controlledId,
          targetExists: Boolean(controlledId && document.getElementById(controlledId)),
        };
      }),
    );
  expect(controlledPanels).toHaveLength(13);
  for (const panel of controlledPanels) {
    expect(panel.controlledId).toBeTruthy();
    expect(panel.targetExists).toBe(true);
  }

  await search.fill('metal');
  await expect(page.locator('.settings-accordion-trigger')).toHaveCount(1);
  await expect(page.locator('#settings-trigger-metal-rates')).toBeVisible();
  await expect(page.locator('#settings-trigger-owners')).toHaveCount(0);
  await expect(page.getByRole('heading', { name: 'Categories & data' })).toBeVisible();
  await expect(page.getByRole('heading', { name: 'Account & security' })).toHaveCount(0);
  await assertNoHorizontalOverflow(page, 'mobile settings filtered list');

  const trigger = page.locator('#settings-trigger-metal-rates');
  await search.focus();
  await page.keyboard.press('Tab');
  await expect(trigger).toBeFocused();
  const focusRing = await trigger.evaluate((element) => {
    const style = getComputedStyle(element);
    const item = element.closest('.settings-accordion-item');
    const itemStyle = item ? getComputedStyle(item) : null;
    return {
      outlineStyle: style.outlineStyle,
      outlineWidth: style.outlineWidth,
      outlineOffset: style.outlineOffset,
      itemOverflow: itemStyle?.overflow,
    };
  });
  expect(focusRing.outlineStyle).toBe('solid');
  expect(focusRing.outlineWidth).toBe('2px');
  expect(focusRing.outlineOffset).toBe('2px');
  expect(focusRing.itemOverflow).toBe('visible');

  await page.keyboard.press('Enter');
  await expect(page).toHaveURL(/\/settings#metal-rates$/);
  await expect(trigger).toHaveAttribute('aria-expanded', 'true');
  const section = page.locator('#metal-rates');
  await expect(section).toBeVisible();
  await expect(section.locator('h2').first()).toBeFocused();
  await assertNoHorizontalOverflow(page, 'mobile settings expanded section');

  await search.fill('no matching setting');
  await expect(page.locator('.settings-accordion-trigger')).toHaveCount(0);
  await expect(page.getByText('No settings match "no matching setting".')).toBeVisible();
  await search.fill('');
  await expect(page.locator('.settings-accordion-trigger')).toHaveCount(13);
  await expect(trigger).toHaveAttribute('aria-expanded', 'true');

  await trigger.click();
  await expect(page).toHaveURL(/\/settings$/);
  await expect(trigger).toHaveAttribute('aria-expanded', 'false');
  await expect(page.locator('#settings-accordion-panel-metal-rates')).toBeHidden();
  await expect(page.locator('#metal-rates')).toHaveCount(0);
  await expect(page.locator('.settings-accordion-trigger[aria-expanded="true"]')).toHaveCount(0);

  await trigger.click();
  await expect(page).toHaveURL(/\/settings#metal-rates$/);
  await expect(trigger).toHaveAttribute('aria-expanded', 'true');
  await expect(page.locator('#metal-rates')).toBeVisible();
});

test('mobile settings deep links scroll to and focus the expanded section on a cold load', async ({
  browser,
}) => {
  const deepLinks = [
    ['household', 'Household details'],
    ['members', 'Members & access'],
    ['agent', 'Agent access'],
  ] as const;

  for (const [id, headingName] of deepLinks) {
    const fresh = await openFreshPage(browser, {
      viewport: { width: 390, height: 844 },
      isMobile: true,
      hasTouch: true,
      storageState: AUTH_STATE_PATH,
    });
    try {
      const page = fresh.page;
      await page.goto(`/settings#${id}`);
      await expect(page.getByRole('heading', { name: 'Settings' })).toBeVisible();
      const trigger = page.locator(`#settings-trigger-${id}`);
      await expect(trigger).toHaveAttribute('aria-expanded', 'true');
      await expect(page.locator('.settings-accordion-trigger[aria-expanded="true"]')).toHaveCount(
        1,
      );
      const section = page.locator(`#${id}`);
      await expect(section).toBeVisible();
      const heading = section.getByRole('heading', { level: 2, name: headingName });
      await expect(heading).toBeFocused();
      await expect.poll(() => page.evaluate(() => window.scrollY)).toBeGreaterThan(0);
      await expect
        .poll(async () => {
          const box = await heading.boundingBox();
          return Boolean(box && box.y >= 0 && box.y + box.height <= 844);
        })
        .toBe(true);
      await assertNoHorizontalOverflow(page, `mobile cold deep link #${id}`);
      expectNoPageDiagnostics(fresh.diagnostics, `mobile cold deep link #${id}`);
    } finally {
      await fresh.close();
    }
  }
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
  await expect(page.locator('.detail-card')).toHaveCount(0);
  await expect(page.getByRole('tablist', { name: 'Asset sections' }).getByRole('tab')).toHaveCount(3);
  await assertNoHorizontalOverflow(page, 'mobile asset detail overview');
  await page.getByRole('tab', { name: 'Details' }).click();
  await expect(page).toHaveURL(/#details$/);
  await expect(page.getByRole('heading', { name: 'Asset details' })).toBeVisible();
  await assertNoHorizontalOverflow(page, 'mobile asset details panel');
  await page.getByRole('tab', { name: 'Overview' }).click();
  await expect(page).toHaveURL(new RegExp(`/assets/${asset.id}$`));
  await page.getByRole('button', { name: 'Edit asset' }).click();
  await expect(page.getByRole('heading', { name: 'Edit asset' })).toBeVisible();
  await expect(page.locator('.edit-form-section')).toHaveCount(4);
  await assertNoHorizontalOverflow(page, 'mobile asset edit panel');
  await page.getByRole('button', { name: 'Cancel' }).click();

  await page.goto(`/loans/${loan.id}`);
  await expect(page.getByRole('heading', { name: loanName, exact: true })).toBeVisible();
  await expect(page.locator('.detail-big')).toBeVisible();
  await expect(page.locator('.detail-card')).toHaveCount(0);
  await expect(page.getByRole('tablist', { name: 'Loan sections' }).getByRole('tab')).toHaveCount(4);
  await assertNoHorizontalOverflow(page, 'mobile loan detail overview');
  await page.goto(`/loans/${loan.id}#details`);
  await expect(page).toHaveURL(/#details$/);
  await expect(page.getByRole('heading', { name: 'Loan details' })).toBeVisible();
  await assertNoHorizontalOverflow(page, 'mobile loan details panel');
  await page.getByRole('tab', { name: 'Overview' }).click();
  await expect(page).toHaveURL(new RegExp(`/loans/${loan.id}$`));
});

test('mobile camera capture, preview and upload for asset photos and documents', async ({
  page,
}) => {
  await page.addInitScript(() => {
    Object.defineProperty(navigator, 'mediaDevices', {
      configurable: true,
      value: {
        enumerateDevices: async () => [
          {
            deviceId: 'e2e-camera',
            groupId: 'e2e-camera-group',
            kind: 'videoinput',
            label: 'E2E rear camera',
          },
        ],
      },
    });
  });
  const suffix = uniqueSuffix();
  const assetName = `Mobile Camera Asset ${suffix}`;
  const assetResponse = await apiPost(page, '/api/v1/assets', {
    category: 'cash',
    name: assetName,
    invested_paise: 100_000,
    current_value_paise: 100_000,
    owner_allocations: { [E2E_NAME]: 100 },
  });
  expect(assetResponse.ok(), await assetResponse.text()).toBeTruthy();
  const asset = (await assetResponse.json()) as { id: number };

  await page.goto(`/assets/${asset.id}`);
  await page
    .getByRole('tablist', { name: 'Asset sections' })
    .getByRole('tab', { name: 'Documents' })
    .click();
  await expect(page.getByRole('heading', { name: 'Media & documents' })).toBeVisible();

  const imagesPanel = page.locator(`section[aria-labelledby="asset-images-${asset.id}"]`);
  const cameraInput = page.locator(`#asset-images-camera-${asset.id}`);
  const cameraButton = imagesPanel.getByRole('button', { name: 'Take photo with camera' });
  const choosePhotos = imagesPanel.getByRole('button', { name: 'Choose photos from device' });
  await expect(cameraInput).toHaveAttribute('type', 'file');
  await expect(cameraInput).toHaveAttribute('accept', 'image/*');
  await expect(cameraInput).toHaveAttribute('capture', 'environment');
  await expect(cameraButton).toBeVisible();
  await expect(choosePhotos).toBeVisible();
  await assertNoHorizontalOverflow(page, 'mobile asset camera actions');

  const largePngBase64 = await page.evaluate(async () => {
    const canvas = document.createElement('canvas');
    canvas.width = 2400;
    canvas.height = 1200;
    const context = canvas.getContext('2d');
    if (!context) throw new Error('Canvas unavailable');
    context.fillStyle = '#c9a227';
    context.fillRect(0, 0, canvas.width, canvas.height);
    const blob = await new Promise<Blob | null>((resolve) =>
      canvas.toBlob(resolve, 'image/png'),
    );
    if (!blob) throw new Error('Could not generate test image');
    const bytes = new Uint8Array(await blob.arrayBuffer());
    let binary = '';
    for (let offset = 0; offset < bytes.length; offset += 0x8000) {
      binary += String.fromCharCode(...bytes.subarray(offset, offset + 0x8000));
    }
    return btoa(binary);
  });

  const largePhotoPayload = {
    name: 'necklace.png',
    mimeType: 'image/png',
    buffer: Buffer.from(largePngBase64, 'base64'),
  };
  async function chooseLargePhoto() {
    const [chooser] = await Promise.all([
      page.waitForEvent('filechooser'),
      choosePhotos.click(),
    ]);
    await chooser.setFiles(largePhotoPayload);
  }
  await chooseLargePhoto();
  const photoPreview = page.getByRole('dialog', { name: 'Photo preview' });
  await expect(photoPreview).toBeVisible();
  await expect(photoPreview.getByRole('button', { name: 'Upload' })).toBeFocused();
  await page.keyboard.press('Escape');
  await expect(photoPreview).toBeHidden();
  await expect(choosePhotos).toBeFocused();

  await chooseLargePhoto();
  await expect(photoPreview).toBeVisible();
  await expect(photoPreview.getByText('necklace.jpg')).toBeVisible();
  await expect(photoPreview.getByText(/Original .* Resized/)).toBeVisible();
  await expect(photoPreview.getByRole('button', { name: 'Upload' })).toBeVisible();
  await expect(photoPreview.getByRole('button', { name: 'Cancel' })).toBeVisible();
  await assertNoHorizontalOverflow(page, 'mobile photo preview');
  const beforeUpload = await apiGetJson<unknown[]>(page, `/api/v1/assets/${asset.id}/images`);
  expect(beforeUpload).toHaveLength(0);

  await photoPreview.getByRole('button', { name: 'Upload' }).click();
  await expect(page.locator('.notice', { hasText: '1 image uploaded.' })).toBeVisible();
  await expect(page.getByAltText('necklace.jpg')).toBeVisible();

  const smallPng = Buffer.from(
    'iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAQAAAC1HAwCAAAAC0lEQVR42mNk+A8AAQUBAScY42YAAAAASUVORK5CYII=',
    'base64',
  );
  const smallPhotoPayload = {
    name: 'ring.png',
    mimeType: 'image/png',
    buffer: smallPng,
  };
  async function takeSmallPhoto() {
    const [chooser] = await Promise.all([
      page.waitForEvent('filechooser'),
      cameraButton.click(),
    ]);
    expect(await chooser.element().getAttribute('id')).toBe(
      `asset-images-camera-${asset.id}`,
    );
    await chooser.setFiles(smallPhotoPayload);
  }
  await takeSmallPhoto();
  const cameraPreview = page.getByRole('dialog', { name: 'Photo preview' });
  await expect(cameraPreview).toBeVisible();
  await expect(cameraPreview.getByRole('button', { name: 'Use photo' })).toBeVisible();
  await expect(cameraPreview.getByRole('button', { name: 'Retake' })).toBeVisible();
  const [chooser] = await Promise.all([
    page.waitForEvent('filechooser'),
    cameraPreview.getByRole('button', { name: 'Retake' }).click(),
  ]);
  expect(await chooser.element().getAttribute('id')).toBe(`asset-images-camera-${asset.id}`);
  await expect(cameraPreview).toBeHidden();
  await expect(cameraButton).toBeFocused();
  await chooser.setFiles([]);

  await takeSmallPhoto();
  await expect(cameraPreview).toBeVisible();
  await expect(cameraPreview.getByRole('button', { name: 'Use photo' })).toBeFocused();
  await cameraPreview.getByRole('button', { name: 'Use photo' }).click();
  await expect(page.getByAltText('ring.png')).toBeVisible();

  const documents = page.getByRole('region', { name: 'Documents' });
  await expect(documents.getByRole('button', { name: 'Take photo with camera' })).toBeVisible();
  await expect(
    documents.getByRole('button', { name: 'Choose documents from device' }),
  ).toBeVisible();
  await documents.locator('input[type="file"]:not([capture])').setInputFiles({
    name: 'valuation.txt',
    mimeType: 'text/plain',
    buffer: Buffer.from('Valuation note for the necklace.\n'),
  });
  const documentPreview = page.getByRole('dialog', { name: 'Document preview' });
  await expect(documentPreview).toBeVisible();
  await expect(documentPreview.getByText('valuation.txt')).toBeVisible();
  await documentPreview.getByRole('button', { name: 'Upload' }).click();
  await expect(documents.locator('.notice')).toContainText('1 document uploaded.');
  await expect(documents.getByText('valuation.txt', { exact: true })).toBeVisible();
  await assertNoHorizontalOverflow(page, 'mobile asset media after uploads');
});
