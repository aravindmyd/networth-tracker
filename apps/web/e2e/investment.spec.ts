import { apiGetJson, E2E_NAME, expect, test, uniqueSuffix } from './support';

interface InvestmentSummaryDto {
  transactions: { kind: string }[];
  total_contributions_paise: number;
  total_redemptions_paise: number;
}

interface MemberLedgersDto {
  members: { owner: string; transactions: unknown[] }[];
  reconciliation: { reconciles: boolean };
}

test('create a stocks investment account and manage its member ledger', async ({ page }) => {
  const invName = `E2E Stocks ${uniqueSuffix()}`;
  await page.goto('/assets');
  await expect(page.getByRole('heading', { name: 'Assets' })).toBeVisible();
  await page.getByRole('button', { name: 'Add asset' }).first().click();
  let assetDialog = page.getByRole('dialog', { name: 'Add asset' });
  await expect(assetDialog).toBeVisible();
  await expect(assetDialog.locator('#asset-name')).toBeVisible();
  await assetDialog.locator('#asset-category').selectOption('stocks');
  await expect(assetDialog.locator('#asset-owner option', { hasText: E2E_NAME })).toHaveCount(1);
  await assetDialog.locator('#asset-name').fill(invName);
  await assetDialog.locator('#asset-owner').selectOption(E2E_NAME);
  await assetDialog.locator('#asset-invested').fill('50000');
  await assetDialog.locator('#asset-acquired').fill('2020-02-01');
  await assetDialog.getByRole('button', { name: 'Add notes' }).click();
  await assetDialog.locator('#asset-notes').fill('E2E investment account');
  await assetDialog.getByRole('button', { name: 'Add asset' }).click();
  await expect(assetDialog).toBeHidden();

  await expect(page.locator('.notice')).toContainText(`${invName} added.`);
  await page.getByRole('link', { name: invName, exact: true }).click();
  await expect(page).toHaveURL(/\/assets\/\d+$/);
  await expect(page.getByRole('heading', { name: invName, exact: true })).toBeVisible();
  await expect(page.locator('.detail-big')).toHaveText('₹50,000');
  await expect(page.locator('.detail-card')).toHaveCount(0);
  await expect(page.getByRole('tablist', { name: 'Asset sections' }).getByRole('tab')).toHaveCount(4);

  await page.getByRole('tab', { name: 'Statement' }).click();
  await expect(page).toHaveURL(/#investment-statement$/);
  await page.getByRole('button', { name: 'By family member' }).click();
  await expect(page).toHaveURL(/#members$/);
  await expect(page.getByRole('heading', { name: 'By family member' })).toBeVisible();
  await expect(
    page.getByRole('tablist', { name: 'Family member investment sub-ledgers' }),
  ).toBeVisible();
  await expect(page.getByRole('tab', { name: /Aarav/ })).toBeVisible();
  await expect(page.locator('#investment-member-panel')).toContainText(E2E_NAME);
  await expect(page.locator('#investment-member-panel')).toContainText('₹50,000');

  await page.getByRole('button', { name: 'Statement', exact: true }).click();
  await expect(page).toHaveURL(/#investment-statement$/);
  const statement = page.getByRole('region', { name: 'Investment account statement' });
  await expect(statement).toBeVisible();

  await page.locator('#investment-kind').selectOption('investment');
  await page.locator('#investment-amount').fill('10000');
  await page.locator('#investment-date').fill('2020-06-01');
  await page.locator('#investment-note').fill('E2E contribution');
  await page.getByRole('button', { name: 'Add investment', exact: true }).click();
  await expect(
    page.locator('.notice').filter({ hasText: `Investment of ₹10,000 recorded in ${invName}.` }),
  ).toBeVisible();
  await expect(statement).toContainText('E2E contribution');
  await expect(statement).toContainText('₹60,000');

  await page.locator('#investment-kind').selectOption('value_update');
  await page.locator('#investment-amount').fill('68000');
  await page.locator('#investment-date').fill('2021-01-01');
  await page.locator('#investment-note').fill('E2E value update');
  await page.getByRole('button', { name: 'Update value', exact: true }).click();
  await expect(
    page.locator('.notice').filter({ hasText: `${invName} value updated to ₹68,000.` }),
  ).toBeVisible();
  await expect(statement).toContainText('E2E value update');
  await expect(statement).toContainText('₹68,000');

  await page.locator('#investment-kind').selectOption('redemption');
  await page.locator('#investment-amount').fill('8000');
  await page.locator('#investment-date').fill('2021-06-01');
  await page.locator('#investment-note').fill('E2E redemption');
  await page.getByRole('button', { name: 'Redeem', exact: true }).click();
  await expect(
    page.locator('.notice').filter({ hasText: `Redemption of ₹8,000 recorded from ${invName}.` }),
  ).toBeVisible();
  await expect(statement).toContainText('E2E redemption');

  const assetId = Number(new URL(page.url()).pathname.split('/').pop());
  const summary = await apiGetJson<InvestmentSummaryDto>(
    page,
    `/api/v1/assets/${assetId}/investment`,
  );
  expect(summary.transactions).toHaveLength(4);
  expect(summary.total_contributions_paise).toBe(6_000_000);
  expect(summary.total_redemptions_paise).toBe(800_000);
  const ledgers = await apiGetJson<MemberLedgersDto>(
    page,
    `/api/v1/assets/${assetId}/investment-ledger`,
  );
  expect(ledgers.members).toHaveLength(1);
  expect(ledgers.members[0].owner).toBe(E2E_NAME);
  expect(ledgers.members[0].transactions).toHaveLength(4);
  expect(ledgers.reconciliation.reconciles).toBe(true);

  await page.getByRole('button', { name: 'Monthly investment' }).click();
  await expect(page).toHaveURL(/#monthly-plan$/);
  const monthly = page.getByRole('region', { name: 'Monthly investment' });
  await expect(monthly).toBeVisible();
  await monthly.getByRole('button', { name: 'Set amount' }).click();
  await page.locator('#investment-monthly-amount').fill('5000');
  await monthly.getByRole('button', { name: 'Save monthly amount' }).click();
  await expect(
    page.locator('.notice').filter({ hasText: 'Monthly investment set to ₹5,000.' }),
  ).toBeVisible();
  await expect(monthly).toContainText('₹5,000');

  // Track the legacy stock account by units + NAV with exact half-up preview/history.
  await page.getByRole('button', { name: 'Units & NAV' }).click();
  await expect(page).toHaveURL(/#units-nav$/);
  const unitsPanel = page.locator('#investment-units-nav');
  await expect(unitsPanel).toBeVisible();
  await unitsPanel.getByRole('button', { name: 'Set units & NAV' }).click();
  await expect(page.locator('#units-nav-units')).toBeFocused();
  await page.locator('#units-nav-units').fill('10.5');
  await page.locator('#units-nav-price').fill('123.4567');
  await page.locator('#units-nav-note').fill('E2E NAV');
  await expect(page.locator('#units-nav-preview')).toContainText('₹1,296.30');
  await expect(page.locator('#units-nav-preview')).toContainText('10.5 units');
  await unitsPanel.getByRole('button', { name: 'Save units & NAV' }).click();
  await expect(
    page.locator('.notice').filter({
      hasText: 'Valuation recorded: 10.5 units × ₹123.4567 = ₹1,296.30.',
    }),
  ).toBeVisible();
  await expect(unitsPanel).toContainText('Tracked by units');
  await expect(unitsPanel).toContainText('10.5 units × ₹123.4567 = ₹1,296.30');
  const history = page.getByRole('region', { name: 'Units and NAV valuation history' });
  await expect(history).toContainText('10.5');
  await expect(history).toContainText('₹123.4567');
  await expect(page.locator('.detail-big')).toHaveText('₹1,296.30');

  await page.getByRole('button', { name: 'Statement', exact: true }).click();
  await expect(page).toHaveURL(/#investment-statement$/);
  await expect(page.getByRole('region', { name: 'Investment account statement' })).toContainText(
    '10.5 units × ₹123.4567/unit',
  );

  // A new mutual-fund account can be created with units + NAV and live calculated value.
  await page.goto('/assets');
  await expect(page.getByRole('heading', { name: 'Assets' })).toBeVisible();
  await page.getByRole('button', { name: 'Add asset' }).first().click();
  assetDialog = page.getByRole('dialog', { name: 'Add asset' });
  await expect(assetDialog).toBeVisible();
  await assetDialog.locator('#asset-category').selectOption('mutual_funds');
  const fundName = `E2E Fund ${uniqueSuffix()}`;
  await assetDialog.locator('#asset-name').fill(fundName);
  await assetDialog.locator('#asset-owner').selectOption(E2E_NAME);
  await assetDialog.locator('#asset-invested').fill('50000');
  await assetDialog.locator('#asset-acquired').fill('2026-01-05');
  await assetDialog.locator('#asset-units').fill('10.5');
  await assetDialog.locator('#asset-nav').fill('123.4567');
  await expect(assetDialog.locator('#asset-units-nav-preview')).toContainText('₹1,296.30');
  await expect(assetDialog.locator('#asset-current')).toHaveValue('1296.30');
  await assetDialog.getByRole('button', { name: 'Add asset' }).click();
  await expect(assetDialog).toBeHidden();
  await expect(page.locator('.notice')).toContainText('added.');
  await page.getByRole('link', { name: fundName, exact: true }).click();
  await expect(page.locator('.detail-big')).toHaveText('₹1,296.30');
  await page.getByRole('tab', { name: 'Statement' }).click();
  await expect(page).toHaveURL(/#investment-statement$/);
  await page.getByRole('button', { name: 'Units & NAV' }).click();
  await expect(page).toHaveURL(/#units-nav$/);
  await expect(page.locator('#investment-units-nav')).toContainText('Tracked by units');
  await expect(page.locator('#investment-units-nav')).toContainText('₹123.4567');

  // The units/NAV panel and history table fit a 390px mobile viewport without page overflow.
  await page.setViewportSize({ width: 390, height: 844 });
  const overflow = await page.evaluate(
    () => document.documentElement.scrollWidth - document.documentElement.clientWidth,
  );
  expect(overflow).toBeLessThanOrEqual(1);
  await expect(page.locator('#investment-units-nav')).toBeVisible();
  await expect(
    page.getByRole('region', { name: 'Units and NAV valuation history' }),
  ).toBeVisible();
});
