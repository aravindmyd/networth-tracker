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

test('summary money values and labels never clip at 1440 to 390px', async ({ page }) => {
  const suffix = uniqueSuffix();
  // Max-safe asset value (₹90,07,19,92,54,74,099.91): large enough to wrap both
  // stat-card values and detail-big figures at 390px.
  const assetPaise = 9_007_199_254_740_991;
  const loanPaise = 4_503_599_627_370_495;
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
    for (const width of [1440, 1024, 768, 390]) {
      await page.setViewportSize({ width, height: 900 });
      for (const path of ['/', '/assets', '/loans', `/assets/${asset.id}`, `/loans/${loan.id}`]) {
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
