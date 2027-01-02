import {
  apiGetJson,
  apiPost,
  assertTableHeaderLayout,
  BASE_URL,
  E2E_NAME,
  expect,
  expectRowMenuActions,
  getCsrfToken,
  test,
  uniqueSuffix,
} from './support';

interface NetWorthResponse {
  net_worth_paise: number;
}

interface AssetXirrResponse {
  xirr_pct: string | null;
  xirr_asset_count: number;
  asset_count: number;
}

test('add, edit, rate-update, archive/restore and search a real-estate asset', async ({ page }) => {
  const suffix = uniqueSuffix();
  const homeName = `E2E Home ${suffix}`;
  const updatedName = `E2E Villa ${suffix}`;
  const cashName = `E2E Cash ${suffix}`;

  await page.goto('/assets');
  await expect(page.getByRole('heading', { name: 'Assets' })).toBeVisible();
  const listTitleY = (await page.locator('h1').boundingBox())?.y ?? 0;
  const before = await apiGetJson<NetWorthResponse>(page, '/api/v1/networth');

  const addAssetButton = page.getByRole('button', { name: 'Add asset' }).first();
  await addAssetButton.click();
  const addDialog = page.getByRole('dialog', { name: 'Add asset' });
  await expect(addDialog).toBeVisible();
  await expect(
    addDialog.getByRole('heading', { name: 'Add asset', exact: true }),
  ).toBeFocused();
  await page.keyboard.press('Escape');
  await expect(addDialog).toBeHidden();
  await expect(page.locator('#asset-name')).toHaveCount(0);
  await expect(addAssetButton).toBeFocused();
  await addAssetButton.click();
  await expect(addDialog).toBeVisible();
  await expect(
    addDialog.getByRole('heading', { name: 'Add asset', exact: true }),
  ).toBeFocused();
  await expect(addDialog.locator('#asset-name')).toBeVisible();
  await addDialog.locator('#asset-category').selectOption('real_estate');
  await expect(addDialog.getByRole('heading', { name: 'Basic details' })).toBeVisible();
  await expect(addDialog.getByRole('heading', { name: 'Ownership' })).toBeVisible();
  await expect(addDialog.getByRole('heading', { name: 'Property cost & valuation' })).toBeVisible();
  await expect(addDialog.getByRole('heading', { name: 'Notes', exact: true })).toBeVisible();
  await expect(addDialog.locator('.edit-panel-intro')).toContainText('area × rate');
  await expect(addDialog.locator('.edit-panel-intro')).not.toContainText('For FD and RD');
  await expect(addDialog.locator('#asset-owner option', { hasText: E2E_NAME })).toHaveCount(1);
  await addDialog.locator('#asset-name').fill(homeName);
  await addDialog.locator('#asset-owner').selectOption(E2E_NAME);
  await addDialog.locator('#asset-invested').fill('100000');
  await addDialog.locator('#asset-area-sqft').fill('1000');
  await addDialog.locator('#asset-rate').fill('200');
  await addDialog.locator('#asset-acquired').fill('2020-01-15');
  await expect(addDialog.locator('#asset-notes')).toBeHidden();
  await addDialog.getByRole('button', { name: 'Add notes' }).click();
  await addDialog.locator('#asset-notes').fill('E2E asset for browser smoke');
  await expect(addDialog).toContainText('Current value: ₹2,00,000');
  await addDialog.getByRole('button', { name: 'Add asset' }).click();
  await expect(addDialog).toBeHidden();

  await expect(page.locator('.notice')).toContainText(`${homeName} added.`);
  const homeLink = page.getByRole('link', { name: homeName, exact: true });
  await expect(homeLink).toBeVisible();
  await homeLink.click();
  await expect(page).toHaveURL(/\/assets\/\d+$/);
  await expect(page.getByRole('heading', { name: homeName, exact: true })).toBeVisible();
  const detailTitleY = (await page.locator('h1').boundingBox())?.y ?? 0;
  expect(Math.abs(detailTitleY - listTitleY)).toBeLessThanOrEqual(1);
  await expect(page.locator('.detail-big')).toHaveText('₹2,00,000');
  await expect(page.locator('.ownership-summary')).toContainText(`${E2E_NAME} 100%`);
  await expect(page.locator('.detail-card')).toHaveCount(0);
  const assetTabs = page.getByRole('tablist', { name: 'Asset sections' });
  await expect(assetTabs.getByRole('tab')).toHaveCount(3);
  const overviewTab = assetTabs.getByRole('tab', { name: 'Overview' });
  const documentsTab = assetTabs.getByRole('tab', { name: 'Documents' });
  const detailsTab = assetTabs.getByRole('tab', { name: 'Details' });
  await expect(overviewTab).toHaveAttribute('aria-selected', 'true');
  await expect(page.getByRole('tabpanel', { name: 'Overview' })).toBeVisible();
  const assetId = Number(new URL(page.url()).pathname.split('/').pop());

  // Old hash routes open the matching tab.
  await page.goto(`/assets/${assetId}#media`);
  await expect(documentsTab).toHaveAttribute('aria-selected', 'true');
  await expect(page.getByRole('heading', { name: 'Media & documents' })).toBeVisible();
  await page.goto(`/assets/${assetId}#details`);
  await expect(detailsTab).toHaveAttribute('aria-selected', 'true');
  await expect(page.getByRole('heading', { name: 'Asset details' })).toBeVisible();
  await page.goto(`/assets/${assetId}`);
  await expect(overviewTab).toHaveAttribute('aria-selected', 'true');

  await overviewTab.focus();
  await page.keyboard.press('ArrowRight');
  await expect(documentsTab).toHaveAttribute('aria-selected', 'true');
  await expect(documentsTab).toBeFocused();
  const documentsPanel = page.getByRole('tabpanel', { name: 'Documents' });
  await expect(documentsPanel).toBeVisible();
  await expect(documentsPanel).toHaveAttribute(
    'aria-labelledby',
    (await documentsTab.getAttribute('id')) ?? '',
  );
  await page.keyboard.press('ArrowRight');
  await expect(detailsTab).toHaveAttribute('aria-selected', 'true');
  await expect(detailsTab).toBeFocused();
  await page.keyboard.press('Home');
  await expect(overviewTab).toHaveAttribute('aria-selected', 'true');
  await expect(overviewTab).toBeFocused();

  await page.getByRole('button', { name: 'Manage property rate' }).click();
  await expect(page).toHaveURL(/#property-rate$/);
  await expect(page.getByRole('heading', { name: 'Property rate' })).toBeVisible();
  await page.locator('#real-estate-rate').fill('250');
  await page.locator('#real-estate-rate-date').fill('2021-01-01');
  await page.locator('#real-estate-rate-note').fill('E2E broker rate');
  await page.getByRole('button', { name: 'Update rate' }).click();
  await expect(page.locator('.notice')).toContainText('Rate updated to ₹250/sq.ft');
  await expect(page.locator('.detail-big')).toHaveText('₹2,50,000');
  await expect(page.getByText('₹250/sq.ft').first()).toBeVisible();

  await page.getByRole('button', { name: 'Edit asset' }).click();
  await expect(page).toHaveURL(/#edit$/);
  await expect(page.getByRole('heading', { name: 'Edit asset' })).toBeVisible();
  await expect(page.getByRole('heading', { name: 'Basic details' })).toBeVisible();
  await expect(page.getByRole('group', { name: 'Ownership' })).toBeVisible();
  await expect(page.getByRole('heading', { name: 'Property cost & valuation' })).toBeVisible();
  await expect(page.getByRole('heading', { name: 'Notes', exact: true })).toBeVisible();
  await expect(page.getByRole('button', { name: 'Close edit' })).toHaveCount(0);
  await expect(page.locator('.edit-panel-intro')).toContainText('area × rate');
  await expect(page.locator('.edit-panel-intro')).not.toContainText('For FD and RD');
  await page.locator('#edit-asset-name').fill(updatedName);
  await page.locator('section.panel form').getByRole('button', { name: 'Save changes' }).click();
  await expect(page).toHaveURL(/\/assets\/\d+$/);
  await expect(page.locator('.notice')).toContainText(`${updatedName} updated.`);
  await expect(page.getByRole('heading', { name: updatedName, exact: true })).toBeVisible();
  await expect(page.locator('.detail-big')).toHaveText('₹2,50,000');

  await expect
    .poll(async () => (await apiGetJson<NetWorthResponse>(page, '/api/v1/networth')).net_worth_paise)
    .toBe(before.net_worth_paise + 25_000_000);

  const pageheadActions = page.locator('.pagehead-actions');
  await expect(pageheadActions.getByRole('button', { name: 'Archive' })).toHaveCount(0);
  await expect(pageheadActions.getByRole('button', { name: 'Delete asset' })).toHaveCount(0);
  const moreActionsButton = page.getByRole('button', { name: 'More actions' });
  await moreActionsButton.click();
  const archiveItem = page.getByRole('menuitem', { name: 'Archive' });
  await expect(archiveItem).toHaveClass(/is-danger/);
  await expect(page.getByRole('menuitem').last()).toHaveText('Archive');
  await archiveItem.click();
  await expect(page.getByRole('heading', { name: `Archive ${updatedName}?` })).toBeFocused();
  await page.keyboard.press('Escape');
  await expect(page.getByRole('heading', { name: `Archive ${updatedName}?` })).toHaveCount(0);
  await expect(moreActionsButton).toBeFocused();
  await moreActionsButton.click();
  await page.getByRole('menuitem', { name: 'Archive' }).click();
  await expect(page.getByRole('heading', { name: `Archive ${updatedName}?` })).toBeFocused();
  await page.getByRole('button', { name: 'Cancel' }).click();
  await expect(moreActionsButton).toBeFocused();
  await moreActionsButton.click();
  await page.getByRole('menuitem', { name: 'Archive' }).click();
  await expect(page.getByRole('heading', { name: `Archive ${updatedName}?` })).toBeFocused();
  await page.getByRole('button', { name: 'Archive asset' }).click();
  await expect(page.locator('.notice')).toContainText(`${updatedName} archived. It is now in Archived`);
  await expect(page.locator('.pagehead-actions').getByRole('button', { name: 'Restore' })).toHaveCount(0);
  await expect
    .poll(async () => (await apiGetJson<NetWorthResponse>(page, '/api/v1/networth')).net_worth_paise)
    .toBe(before.net_worth_paise);

  await page.getByRole('button', { name: 'More actions' }).click();
  await page.getByRole('menuitem', { name: 'Restore' }).click();
  await expect(page.locator('.notice')).toContainText(`${updatedName} restored to active assets.`);
  await expect
    .poll(async () => (await apiGetJson<NetWorthResponse>(page, '/api/v1/networth')).net_worth_paise)
    .toBe(before.net_worth_paise + 25_000_000);

  // A second differently named asset verifies search/filter exclusion and scoped summaries.
  const cashResponse = await apiPost(page, '/api/v1/assets', {
    category: 'cash',
    name: cashName,
    invested_paise: 500_000,
    current_value_paise: 500_000,
    owner_allocations: { [E2E_NAME]: 100 },
  });
  expect(cashResponse.ok(), await cashResponse.text()).toBeTruthy();

  await page.goto('/assets');
  await expect(page.getByRole('heading', { name: 'Assets' })).toBeVisible();
  const search = page.getByLabel('Search assets');
  const updatedLink = page.getByRole('link', { name: updatedName, exact: true });
  const cashLink = page.getByRole('link', { name: cashName, exact: true });

  const xirrHeader = page.locator('.assets-table thead th').filter({ hasText: 'Return (XIRR)' });
  await expect(xirrHeader).toHaveCount(1);
  await expect(xirrHeader).toHaveAttribute('title', 'Annualised return (XIRR)');
  await expect(page.locator('.assets-table thead .th-sub')).toHaveCount(0);
  await assertTableHeaderLayout(page, '.assets-table', 'Assets table', {
    numericHeaders: ['Invested', 'Current value', 'Gain / loss', 'Return (XIRR)', 'Last valued'],
  });
  const assetNameHeader = page.locator('.assets-table thead th').filter({ hasText: 'Asset' }).first();
  await expect(assetNameHeader).toHaveAttribute('aria-sort', 'ascending');
  await assetNameHeader.getByRole('button', { name: 'Asset' }).click();
  await expect(assetNameHeader).toHaveAttribute('aria-sort', 'descending');
  const currentValueHeader = page.locator('.assets-table thead th').filter({ hasText: 'Current value' });
  await currentValueHeader.getByRole('button', { name: 'Current value' }).click();
  await expect(currentValueHeader).toHaveAttribute('aria-sort', 'descending');
  await expect(assetNameHeader).toHaveAttribute('aria-sort', 'none');
  await assetNameHeader.getByRole('button', { name: 'Asset' }).click();
  await expect(assetNameHeader).toHaveAttribute('aria-sort', 'ascending');

  const filterAlignment = await page.evaluate(() => {
    const bar = document.querySelector<HTMLElement>('.assets-page .filter-bar');
    const pills = bar?.querySelector<HTMLElement>('.filter-pills');
    const controls = bar?.querySelector<HTMLElement>('.filter-controls');
    if (!bar || !pills || !controls) return null;
    const pillBoxes = [...pills.querySelectorAll<HTMLElement>('.pill')].map((el) =>
      el.getBoundingClientRect(),
    );
    const inputBoxes = [...controls.querySelectorAll<HTMLElement>('.input')]
      .filter((el) => el.getClientRects().length > 0)
      .map((el) => el.getBoundingClientRect());
    const barBox = bar.getBoundingClientRect();
    const pillsBox = pills.getBoundingClientRect();
    const controlsBox = controls.getBoundingClientRect();
    return {
      oneRow:
        Math.abs(controlsBox.top - pillsBox.top) < 40 &&
        pillBoxes.every((box) => Math.abs(box.top - pillBoxes[0].top) <= 1) &&
        inputBoxes.every((box) => Math.abs(box.top - inputBoxes[0].top) <= 1) &&
        barBox.height < 64,
      centerDelta: Math.abs(
        (pillsBox.top + pillsBox.bottom) / 2 - (controlsBox.top + controlsBox.bottom) / 2,
      ),
    };
  });
  expect(filterAlignment).not.toBeNull();
  expect(filterAlignment?.oneRow, 'Assets desktop filters fit on one row').toBe(true);
  expect(filterAlignment?.centerDelta ?? 99).toBeLessThanOrEqual(2);

  await expectRowMenuActions(
    page,
    page
      .locator('.assets-table tbody tr', { hasText: updatedName })
      .getByRole('button', { name: `Actions for ${updatedName}` }),
    ['View details', 'Edit asset', 'Media & documents'],
    'Assets desktop row menu',
  );

  await search.fill(updatedName);
  await expect(updatedLink).toBeVisible();
  await expect(cashLink).toHaveCount(0);
  const summaryCards = page.locator('.summary-cards');
  await expect(summaryCards).toContainText('₹2,50,000');
  await expect(summaryCards).toContainText('₹1,00,000');
  await expect(summaryCards).toContainText('+₹1,50,000');
  const filteredCard = page.locator('.stat-card').filter({ hasText: 'Filtered XIRR' });
  await expect(filteredCard).toBeVisible();
  const xirr = await apiGetJson<AssetXirrResponse>(
    page,
    `/api/v1/assets/xirr?status=active&group=all&search=${encodeURIComponent(updatedName)}`,
  );
  expect(xirr.asset_count).toBe(1);
  expect(xirr.xirr_asset_count).toBe(1);
  expect(xirr.xirr_pct).not.toBeNull();
  await expect(filteredCard).toContainText(xirr.xirr_pct!);

  await search.fill(cashName);
  await expect(cashLink).toBeVisible();
  await expect(updatedLink).toHaveCount(0);
  await expect(summaryCards).toContainText('₹5,000');
  await expect(page.locator('.stat-card').filter({ hasText: 'Filtered XIRR' })).toContainText('—');

  await search.fill(`zzzz-no-match-${suffix}`);
  await expect(page.getByText('No assets match your search')).toBeVisible();
  await expect(updatedLink).toHaveCount(0);
  await expect(cashLink).toHaveCount(0);
  await expect(page.locator('.stat-card').filter({ hasText: 'Filtered XIRR' })).toContainText('—');
  await expect(page.getByText('No matching assets').first()).toBeVisible();
  const clearFilters = page.getByRole('button', { name: 'Clear filters' });
  await expect(clearFilters).toBeVisible();
  await clearFilters.click();
  await expect(search).toHaveValue('');
  await expect(updatedLink).toBeVisible();
  await expect(cashLink).toBeVisible();

  // Group filter excludes the cash asset, and the selected group's XIRR card matches the API.
  await search.fill('');
  await page.getByRole('button', { name: /^Real Estate \(/ }).click();
  await expect(updatedLink).toBeVisible();
  await expect(cashLink).toHaveCount(0);
  await expect(page.getByText('Real Estate XIRR')).toBeVisible();

  await search.fill(updatedName);
  await expect(summaryCards).toContainText('₹2,50,000');
  await expect(summaryCards).toContainText('₹1,00,000');
  await expect(summaryCards).toContainText('+₹1,50,000');
  const realEstateXirr = await apiGetJson<AssetXirrResponse>(
    page,
    `/api/v1/assets/xirr?status=active&group=real_estate&search=${encodeURIComponent(updatedName)}`,
  );
  expect(realEstateXirr.asset_count).toBe(1);
  expect(realEstateXirr.xirr_asset_count).toBe(1);
  expect(realEstateXirr.xirr_pct).not.toBeNull();
  await expect(
    page.locator('.stat-card').filter({ hasText: 'Real Estate XIRR' }),
  ).toContainText(realEstateXirr.xirr_pct!);

  await page.setViewportSize({ width: 390, height: 844 });
  const mobileAssetCard = page.locator('.assets-mobile-list .mobile-card', {
    hasText: updatedName,
  });
  await expect(mobileAssetCard).toBeVisible();
  await expectRowMenuActions(
    page,
    mobileAssetCard.getByRole('button', { name: `Actions for ${updatedName}` }),
    ['View details', 'Edit asset', 'Media & documents'],
    'Assets mobile card menu',
  );
  await page.setViewportSize({ width: 1440, height: 1000 });
});

test('Sold and Archived empty views with existing active assets offer recovery', async ({
  page,
}) => {
  const suffix = uniqueSuffix();
  const activeName = `E2E Active ${suffix}`;
  const created = await apiPost(page, '/api/v1/assets', {
    category: 'cash',
    name: activeName,
    invested_paise: 250_000,
    current_value_paise: 250_000,
    owner_allocations: { [E2E_NAME]: 100 },
  });
  expect(created.ok(), await created.text()).toBeTruthy();

  const archived = await apiGetJson<Array<{ id: number }>>(
    page,
    '/api/v1/assets?status=archived',
  );
  const csrf = await getCsrfToken(page);
  async function patchStatus(id: number, status: 'active' | 'archived') {
    const response = await page.request.patch(`${BASE_URL}/api/v1/assets/${id}`, {
      headers: { 'X-CSRF-Token': csrf },
      data: { status },
    });
    expect(response.ok(), await response.text()).toBeTruthy();
  }
  for (const asset of archived) await patchStatus(asset.id, 'active');

  try {
    await page.goto('/assets');
    await expect(page.getByRole('heading', { name: 'Assets' })).toBeVisible();
    const statusSelect = page.getByLabel('Filter assets by status');
    const allPill = page.getByRole('button', { name: /^All \(/ });
    const allPillText = (await allPill.textContent())?.trim() ?? '';
    expect(allPillText).toMatch(/^All \([1-9]\d*\)$/);

    await statusSelect.selectOption('sold');
    await expect(page.getByText('No sold assets', { exact: true })).toBeVisible();
    await expect(allPill).toHaveText('All (0)');
    const soldEmpty = page.locator('.empty-card');
    await expect(soldEmpty.getByRole('button', { name: 'Add asset' })).toHaveCount(0);
    await expect(
      soldEmpty.getByRole('button', { name: 'Show active assets' }),
    ).toBeVisible();
    await soldEmpty.getByRole('button', { name: 'Show active assets' }).click();
    await expect(statusSelect).toHaveValue('active');
    await expect(page.getByRole('link', { name: activeName, exact: true })).toBeVisible();

    await statusSelect.selectOption('archived');
    await expect(page.getByText('No archived assets', { exact: true })).toBeVisible();
    await expect(allPill).toHaveText('All (0)');
    const archivedEmpty = page.locator('.empty-card');
    await expect(archivedEmpty.getByRole('button', { name: 'Add asset' })).toHaveCount(0);
    await expect(
      archivedEmpty.getByRole('button', { name: 'Show active assets' }),
    ).toBeVisible();
    await expect(page.getByRole('link', { name: activeName, exact: true })).toHaveCount(0);
  } finally {
    for (const asset of archived) await patchStatus(asset.id, 'archived');
  }
});

test('assets summary cards show MoM change hints when prior snapshot exists', async ({
  page,
}) => {
  await page.route('**/api/v1/assets?status=all*', async (route) => {
    await route.fulfill({
      status: 200,
      contentType: 'application/json',
      body: JSON.stringify([
        {
          id: 9201,
          household_id: 1,
          name: 'MoM Index Fund',
          category: 'mutual_fund',
          owner: E2E_NAME,
          invested_paise: 10_500_000,
          current_value_paise: 12_100_000,
          current_value_available: true,
          valuation_on: '2027-01-01',
          valuation_stale: false,
          valuation_age_days: 1,
          valuation_message: null,
          xirr_pct: null,
          status: 'active',
          details: {},
          owners: [{ owner: E2E_NAME, share_pct: 100 }],
          note: null,
        },
      ]),
    });
  });
  await page.route('**/api/v1/history*', async (route) => {
    await route.fulfill({
      status: 200,
      contentType: 'application/json',
      body: JSON.stringify([
        {
          id: 802,
          month: '2026-12',
          source: 'auto',
          assets_paise: 11_000_000,
          liabilities_paise: 0,
          net_worth_paise: 11_000_000,
          invested_paise: 10_000_000,
          note: null,
          locked: true,
        },
      ]),
    });
  });

  await page.goto('/assets');
  const cards = page.locator('.summary-cards > .stat-card');
  // Total assets: 12,100,000 vs 11,000,000 = +₹11,000 (10.0%)
  await expect(cards.nth(0)).toContainText('↑ ₹11,000 (10.0%) vs Dec');
  await expect(cards.nth(0).locator('.stat-card-hint')).toHaveClass(/is-positive/);
  // Total invested: 10,500,000 vs 10,000,000 = +₹5,000 (5.0%)
  await expect(cards.nth(1)).toContainText('↑ ₹5,000 (5.0%) vs Dec');
  await expect(cards.nth(1).locator('.stat-card-hint')).toHaveClass(/is-positive/);

  await page.setViewportSize({ width: 1440, height: 900 });
  const desktopOverflow = await page.evaluate(
    () => document.documentElement.scrollWidth - window.innerWidth,
  );
  expect(desktopOverflow).toBeLessThanOrEqual(0);

  await page.setViewportSize({ width: 390, height: 844 });
  const mobileOverflow = await page.evaluate(
    () => document.documentElement.scrollWidth - window.innerWidth,
  );
  expect(mobileOverflow).toBeLessThanOrEqual(0);
});

test('assets summary cards show MoM hints when filtered by asset group', async ({ page }) => {
  await page.route('**/api/v1/assets?status=all*', async (route) => {
    await route.fulfill({
      status: 200,
      contentType: 'application/json',
      body: JSON.stringify([
        {
          id: 9202,
          household_id: 1,
          name: 'MoM Equity Fund',
          category: 'mutual_funds',
          owner: E2E_NAME,
          invested_paise: 5_500_000,
          current_value_paise: 6_600_000,
          current_value_available: true,
          valuation_on: '2027-01-01',
          valuation_stale: false,
          valuation_age_days: 1,
          valuation_message: null,
          xirr_pct: null,
          status: 'active',
          details: {},
          owners: [{ owner: E2E_NAME, share_pct: 100 }],
          note: null,
        },
        {
          id: 9203,
          household_id: 1,
          name: 'MoM Flat',
          category: 'real_estate',
          owner: E2E_NAME,
          invested_paise: 20_000_000,
          current_value_paise: 25_000_000,
          current_value_available: true,
          valuation_on: '2027-01-01',
          valuation_stale: false,
          valuation_age_days: 1,
          valuation_message: null,
          xirr_pct: null,
          status: 'active',
          details: {},
          owners: [{ owner: E2E_NAME, share_pct: 100 }],
          note: null,
        },
      ]),
    });
  });

  const requestedGroups: Array<string | null> = [];
  await page.route('**/api/v1/history*', async (route) => {
    const url = new URL(route.request().url());
    const assetGroup = url.searchParams.get('asset_group');
    requestedGroups.push(assetGroup);
    const assetsVal = assetGroup === 'equity' ? 6_000_000 : 30_000_000;
    const investedVal = assetGroup === 'equity' ? 5_000_000 : 25_000_000;
    await route.fulfill({
      status: 200,
      contentType: 'application/json',
      body: JSON.stringify([
        {
          id: 804,
          month: '2026-12',
          source: 'auto',
          assets_paise: assetsVal,
          liabilities_paise: 0,
          net_worth_paise: assetsVal,
          invested_paise: investedVal,
          note: null,
          locked: true,
        },
      ]),
    });
  });

  await page.goto('/assets?category=equity');
  const cards = page.locator('.summary-cards > .stat-card');
  // Total assets: 6,600,000 vs 6,000,000 = +₹6,000 (10.0%)
  await expect(cards.nth(0)).toContainText('↑ ₹6,000 (10.0%) vs Dec');
  await expect(cards.nth(0).locator('.stat-card-hint')).toHaveClass(/is-positive/);
  // Total invested: 5,500,000 vs 5,000,000 = +₹5,000 (10.0%)
  await expect(cards.nth(1)).toContainText('↑ ₹5,000 (10.0%) vs Dec');
  await expect(cards.nth(1).locator('.stat-card-hint')).toHaveClass(/is-positive/);
  expect(requestedGroups).toContain('equity');
});
