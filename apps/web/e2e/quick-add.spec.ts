import {
  apiGetJson,
  apiPost,
  assertNoHorizontalOverflow,
  expect,
  test,
  uniqueSuffix,
} from './support';

interface AssetRow {
  id: number;
  name: string;
  current_value_paise: number;
}

interface ExpenseRow {
  id: number;
  label: string;
  amount_paise: number;
}

interface IncomeEntryRow {
  id: number;
  label: string;
  amount_paise: number;
  month: string;
}

async function ensureActiveAsset(
  page: import('@playwright/test').Page,
  name: string,
): Promise<AssetRow> {
  const existing = await apiGetJson<AssetRow[]>(page, '/api/v1/assets?status=active');
  const found = existing.find((item) => item.name === name);
  if (found) return found;
  const response = await apiPost(page, '/api/v1/assets', {
    name,
    category: 'fd',
    initial_value_paise: 100_000_00,
    owner: null,
  });
  expect(response.ok(), await response.text()).toBeTruthy();
  return (await response.json()) as AssetRow;
}

test('global quick-add creates expense, income, and valuation on desktop', async ({ page }) => {
  await page.setViewportSize({ width: 1440, height: 900 });
  const suffix = uniqueSuffix();
  const expenseLabel = `QA Coffee ${suffix}`;
  const incomeLabel = `QA Bonus ${suffix}`;
  const assetName = `QA FD ${suffix}`;
  const asset = await ensureActiveAsset(page, assetName);

  await page.goto('/');
  await assertNoHorizontalOverflow(page, 'desktop dashboard with quick add');

  const trigger = page.locator('.topbar-quick-add');
  await expect(trigger).toBeVisible();
  await trigger.click();

  const dialog = page.getByRole('dialog', { name: 'Quick add' });
  await expect(dialog).toBeVisible();

  // Expense tab (default)
  await expect(dialog.getByRole('tab', { name: 'Expense' })).toHaveAttribute('aria-selected', 'true');
  await dialog.getByLabel('Description').fill(expenseLabel);
  await dialog.getByLabel('Amount (INR)').fill('450');
  await dialog.getByLabel('Note (optional)').fill('E2E quick add expense');
  await dialog.getByRole('button', { name: 'Save expense' }).click();

  await expect(dialog).toBeHidden();
  await expect(page.locator('.quick-add-toast')).toContainText(expenseLabel);

  const expensesPage = await apiGetJson<{ items: ExpenseRow[] }>(page, '/api/v1/expenses');
  expect(
    expensesPage.items.some((row) => row.label === expenseLabel && row.amount_paise === 45_000),
  ).toBeTruthy();

  // Income tab
  await trigger.click();
  await expect(dialog).toBeVisible();
  await dialog.getByRole('tab', { name: 'Income' }).click();
  await expect(dialog.getByRole('tab', { name: 'Income' })).toHaveAttribute('aria-selected', 'true');
  await dialog.getByLabel('Label').fill(incomeLabel);
  await dialog.getByLabel('Amount (INR)').fill('12500');
  await dialog.getByLabel('Category').selectOption('bonus');
  await dialog.getByRole('button', { name: 'Save income' }).click();

  await expect(dialog).toBeHidden();
  await expect(page.locator('.quick-add-toast')).toContainText(incomeLabel);

  const incomes = await apiGetJson<IncomeEntryRow[]>(page, '/api/v1/income/entries');
  expect(incomes.some((row) => row.label === incomeLabel && row.amount_paise === 1_250_000)).toBeTruthy();

  // Valuation tab
  await trigger.click();
  await expect(dialog).toBeVisible();
  await dialog.getByRole('tab', { name: 'Valuation' }).click();
  await expect(dialog.getByRole('tab', { name: 'Valuation' })).toHaveAttribute('aria-selected', 'true');
  await dialog.getByLabel('Asset').selectOption(String(asset.id));
  await dialog.getByLabel('Value (INR)').fill('150000');
  await dialog.getByRole('button', { name: 'Save valuation' }).click();

  await expect(dialog).toBeHidden();
  await expect(page.locator('.quick-add-toast')).toContainText(assetName);

  const updatedAssets = await apiGetJson<AssetRow[]>(page, '/api/v1/assets?status=active');
  const updated = updatedAssets.find((item) => item.id === asset.id);
  expect(updated?.current_value_paise).toBe(15_000_000);
});

test('mobile quick-add FAB is thumb-reachable above bottom nav and closes on Escape', async ({ page }) => {
  await page.setViewportSize({ width: 390, height: 844 });
  await page.goto('/');
  await assertNoHorizontalOverflow(page, 'mobile dashboard with quick add FAB');

  const fab = page.locator('.quick-add-fab');
  const mnav = page.locator('.mnav');
  await expect(fab).toBeVisible();
  await expect(mnav).toBeVisible();

  const fabBox = await fab.boundingBox();
  const mnavBox = await mnav.boundingBox();
  expect(fabBox).not.toBeNull();
  expect(mnavBox).not.toBeNull();
  expect(fabBox!.width).toBeGreaterThanOrEqual(48);
  expect(fabBox!.height).toBeGreaterThanOrEqual(48);
  expect(fabBox!.y + fabBox!.height).toBeLessThan(mnavBox!.y);

  await fab.click();
  const dialog = page.getByRole('dialog', { name: 'Quick add' });
  await expect(dialog).toBeVisible();
  await expect(dialog.getByRole('tab')).toHaveCount(3);

  await page.keyboard.press('Escape');
  await expect(dialog).toBeHidden();
  await expect(fab).toBeFocused();
});
