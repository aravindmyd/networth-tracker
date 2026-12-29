import { assertNoHorizontalOverflow, expect, test, uniqueSuffix } from './support';

test('reports show empty states when no spending has been recorded', async ({ page }) => {
  await page.goto('/expenses');
  await page.getByRole('group', { name: 'Expense sections' }).getByRole('button', { name: 'Reports' }).click();
  await page.getByRole('button', { name: 'Next month' }).click();
  await expect(page.getByText('No income or outflows recorded for this period yet.')).toBeVisible();
  await expect(page.getByText('No spending to chart')).toBeVisible();
  await expect(page.getByText('No categories yet')).toBeVisible();
});

for (const viewport of [
  { name: 'desktop', width: 1440, height: 1000 },
  { name: 'mobile', width: 390, height: 844 },
]) {
  test(`expense entry and reports remain separate on ${viewport.name}`, async ({ page }) => {
    await page.setViewportSize({ width: viewport.width, height: viewport.height });
    await page.goto('/expenses?new=1');
    const add = page.getByRole('dialog', { name: 'Add expense' });
    await expect(add).toBeVisible();
    const label = `Report expense ${uniqueSuffix()}`;
    const category = `Report category ${uniqueSuffix()}`;
    await add.locator('#exp-label').fill(label);
    await add.locator('#exp-amount').fill('123');
    await add.locator('#exp-category').fill(category);
    await add.getByRole('option', { name: `+ Add "${category}"` }).click();
    await expect(add.locator('#exp-category')).toHaveValue(`${category} (Wants)`);
    await add.getByRole('button', { name: 'Add expense' }).click();
    await expect(add).toBeHidden();
    await expect(page.getByRole('heading', { name: 'Spending calendar' })).toBeVisible();
    await expect(page.getByText(label)).toBeVisible();
    await expect(page.getByRole('heading', { name: 'Money flow' })).toHaveCount(0);

    await page.getByRole('searchbox', { name: 'Search expenses' }).fill(label);
    const sections = page.getByRole('group', { name: 'Expense sections' });
    await sections.getByRole('button', { name: 'Reports' }).click();
    await expect(page.getByRole('heading', { name: 'Money flow' })).toBeVisible();
    await expect(page.getByRole('heading', { name: 'Spending by category' })).toBeVisible();
    await expect(page.getByRole('heading', { name: 'Spending calendar' })).toHaveCount(0);
    await expect(page.getByText(/paying a card bill does not automatically create an expense/i)).toBeVisible();
    await expect(page.getByRole('link', { name: 'Manage categories' })).toHaveAttribute('href', '/settings#expense-categories');
    await page.getByRole('button', { name: 'All time' }).click();
    await expect(page.getByRole('button', { name: 'All time' })).toHaveAttribute('aria-pressed', 'true');
    await expect(page.getByLabel('Select month')).toHaveCount(0);
    await assertNoHorizontalOverflow(page, `${viewport.name} reports`);

    for (const [button, dialog] of [
      [/^Edit /, /^Income for /],
      ['+ Add', 'Loan repayments'],
      ['+ Record premium', 'Insurance premiums'],
    ] as const) {
      const action = button === '+ Add'
        ? page.locator('.exp-stats').getByRole('button', { name: button }).first()
        : page.getByRole('button', { name: button, exact: true });
      await action.click();
      await expect(page.getByRole('dialog', { name: dialog })).toBeVisible();
      await page.keyboard.press('Escape');
    }
    await page.locator('.exp-stats').getByRole('button', { name: '+ Add' }).last().click();
    await expect(page.getByRole('dialog', { name: 'Investments' })).toBeVisible();
    await page.keyboard.press('Escape');

    await page.locator('.exp-donut-legend').getByRole('button', { name: new RegExp(category) }).click();
    await expect(sections.getByRole('button', { name: 'Expenses', exact: true })).toHaveAttribute('aria-current', 'true');
    await expect(page.getByLabel('Filter by category').locator('option:checked')).toHaveText(category);
    await expect(page.getByRole('searchbox', { name: 'Search expenses' })).toHaveValue(label);
    await expect(page.getByRole('heading', { name: 'Spending calendar' })).toBeVisible();
    await expect(page.getByText(label)).toBeVisible();
    await assertNoHorizontalOverflow(page, `${viewport.name} expenses`);
  });
}

test('reports failure is distinct from an empty report and can be retried', async ({ page }) => {
  await page.route('**/api/v1/expenses/summary**', (route) =>
    route.fulfill({ status: 400, contentType: 'application/json', body: JSON.stringify({ detail: 'Report unavailable' }) }),
  );
  await page.goto('/expenses');
  await page.getByRole('group', { name: 'Expense sections' }).getByRole('button', { name: 'Reports' }).click();
  await expect(page.getByText('Report unavailable')).toBeVisible();
  await expect(page.getByText('No spending to chart')).toHaveCount(0);
  await page.getByRole('button', { name: 'Manage income' }).click();
  await expect(page.getByRole('dialog', { name: /^Income for / })).toBeVisible();
  await page.keyboard.press('Escape');
  await page.unroute('**/api/v1/expenses/summary**');
  await page.getByRole('button', { name: 'Retry reports' }).click();
  await expect(page.getByRole('heading', { name: 'Money flow' })).toBeVisible();
});
