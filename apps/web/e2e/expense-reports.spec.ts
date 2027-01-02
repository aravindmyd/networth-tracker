import { assertNoHorizontalOverflow, expect, test, uniqueSuffix } from './support';

function kolkataToday(): string {
  return new Intl.DateTimeFormat('en-CA', { timeZone: 'Asia/Kolkata' }).format(new Date());
}

function shiftMonthValue(monthKey: string, delta: number): string {
  const [year, month] = monthKey.split('-').map(Number);
  const total = year * 12 + (month - 1) + delta;
  const nextYear = Math.floor(total / 12);
  const nextMonth = (total % 12) + 1;
  return `${nextYear}-${String(nextMonth).padStart(2, '0')}`;
}

function formatMonthLabelValue(monthKey: string): string {
  const [year, month] = monthKey.split('-').map(Number);
  return new Intl.DateTimeFormat('en-IN', { month: 'long', year: 'numeric' }).format(
    new Date(year, month - 1, 1),
  );
}


test('reports show empty states when no spending has been recorded', async ({ page }) => {
  await page.goto('/expenses');
  await page.getByRole('group', { name: 'Expense sections' }).getByRole('button', { name: 'Reports' }).click();
  await page.getByRole('button', { name: 'Next month' }).click();
  await expect(page.getByText('No spending recorded for this period yet')).toBeVisible();
  await expect(page.locator('.exp-reports-empty-panel').getByRole('button', { name: 'Add expense' })).toBeVisible();
  await expect(page.getByRole('heading', { name: 'Money flow' })).toHaveCount(0);
  await expect(page.getByRole('heading', { name: 'Top expense categories' })).toHaveCount(0);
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
    await expect(page.getByRole('heading', { name: 'Money flow' })).toHaveCount(0);
    await expect(page.locator('.exp-reports-stats')).toBeVisible();
    await expect(page.getByRole('heading', { name: 'Spending by category' })).toBeVisible();
    await expect(page.getByRole('heading', { name: 'Top expense categories' })).toHaveCount(0);
    await expect(page.getByRole('heading', { name: 'Spending calendar' })).toHaveCount(0);
    const disclaimer = page.locator('details.exp-report-disclosure');
    await expect(disclaimer).toBeVisible();
    await expect(page.getByText(/credit card purchases count when recorded/i)).toBeHidden();
    await disclaimer.locator('summary').click();
    await expect(page.getByText(/credit card purchases count when recorded/i)).toBeVisible();
    await expect(page.locator('.exp-budget-link')).toHaveCount(0);
    await expect(page.getByRole('link', { name: 'Manage categories' })).toHaveAttribute('href', '/settings#expense-categories');
    const breakdownTabs = page.getByRole('group', { name: 'Category breakdown view' });
    await expect(breakdownTabs).toBeVisible();
    await breakdownTabs.getByRole('button', { name: 'Bars' }).click();
    await expect(
      page.locator('.exp-top-bars:not([aria-label="Income by category breakdown"])'),
    ).toBeVisible();
    await breakdownTabs.getByRole('button', { name: 'Donut' }).click();
    await expect(page.locator('.exp-donut-legend')).toBeVisible();
    await page.getByRole('button', { name: 'All time' }).click();
    await expect(page.getByRole('button', { name: 'All time' })).toHaveAttribute('aria-pressed', 'true');
    await expect(page.getByLabel('Select month')).toHaveCount(0);
    await assertNoHorizontalOverflow(page, `${viewport.name} reports`);

    await page.locator('.exp-reports-stats').getByRole('button', { name: 'Edit income', exact: true }).click();
    await expect(page.getByRole('dialog', { name: /^Income for / })).toBeVisible();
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
  await expect(page.locator('.exp-reports-stats')).toBeVisible();
});


for (const viewport of [
  { name: 'desktop', width: 1440, height: 1000 },
  { name: 'mobile', width: 390, height: 844 },
]) {
  test(`reports keep period context, add-expense dates and income action aligned on ${viewport.name}`, async ({
    page,
  }) => {
    await page.setViewportSize({ width: viewport.width, height: viewport.height });
    const today = kolkataToday();
    const currentMonth = today.slice(0, 7);
    const previousMonth = shiftMonthValue(currentMonth, -1);
    const previousLabel = formatMonthLabelValue(previousMonth);

    await page.goto('/expenses');
    await page
      .getByRole('group', { name: 'Expense sections' })
      .getByRole('button', { name: 'Reports' })
      .click();
    const periodScope = page.getByRole('group', { name: 'Period scope' });
    const pageAdd = page.locator('.pagehead-actions').getByRole('button', {
      name: 'Add expense',
    });

    await expect(periodScope.getByRole('button', { name: 'This month' })).toHaveAttribute(
      'aria-pressed',
      'true',
    );
    await pageAdd.click();
    let addDialog = page.getByRole('dialog', { name: 'Add expense' });
    await expect(addDialog.locator('#exp-date')).toHaveValue(today);
    await page.keyboard.press('Escape');
    await expect(addDialog).toBeHidden();

    await page.getByRole('button', { name: 'Previous month' }).click();
    await expect(
      periodScope.getByRole('button', { name: 'Selected month' }),
    ).toHaveAttribute('aria-pressed', 'true');
    await expect(periodScope.getByRole('button', { name: 'This month' })).toHaveCount(0);
    await expect(page.locator('.exp-month-label-long')).toHaveText(previousLabel);
    await pageAdd.click();
    addDialog = page.getByRole('dialog', { name: 'Add expense' });
    const viewedMonthDate = await addDialog.locator('#exp-date').inputValue();
    expect(viewedMonthDate.startsWith(`${previousMonth}-`)).toBe(true);
    await page.keyboard.press('Escape');
    await expect(addDialog).toBeHidden();

    await periodScope.getByRole('button', { name: 'All time' }).click();
    const incomeAction = page.locator('.exp-reports-stats').getByRole('button', {
      name: 'Edit income',
    });
    await expect(incomeAction).toBeVisible();
    await expect(page.locator('.exp-reports-stats').getByRole('button', { name: /^Edit [A-Z]/ })).toHaveCount(0);
    await pageAdd.click();
    addDialog = page.getByRole('dialog', { name: 'Add expense' });
    await expect(addDialog.locator('#exp-date')).toHaveValue(today);
    await page.keyboard.press('Escape');
    await expect(addDialog).toBeHidden();

    await incomeAction.click();
    const incomeDialog = page.getByRole('dialog', {
      name: `Income for ${previousLabel}`,
    });
    await expect(incomeDialog).toBeVisible();
    await expect(incomeDialog).toContainText(previousLabel);
    await page.keyboard.press('Escape');
    await expect(incomeDialog).toBeHidden();
  });
}

test('mobile reports stat cards use a compact two-column grid without overflow', async ({
  page,
}) => {
  await page.setViewportSize({ width: 390, height: 844 });
  await page.goto('/expenses');
  await page
    .getByRole('group', { name: 'Expense sections' })
    .getByRole('button', { name: 'Reports' })
    .click();
  const stats = page.locator('.exp-reports-stats');
  await expect(stats).toBeVisible();
  const count = await stats.locator('.stat-card').count();
  expect(count).toBeGreaterThanOrEqual(3);
  expect(count).toBeLessThanOrEqual(4);
  const boxes = await stats.locator('.stat-card').evaluateAll((cards) =>
    cards.map((card) => {
      const rect = card.getBoundingClientRect();
      return {
        left: rect.left,
        right: rect.right,
        top: rect.top,
        bottom: rect.bottom,
        width: rect.width,
        height: rect.height,
        scrollWidth: card.scrollWidth,
        clientWidth: card.clientWidth,
      };
    }),
  );
  expect(Math.abs(boxes[0].top - boxes[1].top)).toBeLessThanOrEqual(1);
  expect(boxes[1].left).toBeGreaterThan(boxes[0].left);
  expect(boxes[2].top).toBeGreaterThan(boxes[0].top);
  if (count === 3) {
    expect(Math.abs(boxes[2].left - boxes[0].left)).toBeLessThanOrEqual(1);
    expect(Math.abs(boxes[2].right - boxes[1].right)).toBeLessThanOrEqual(1);
  } else {
    expect(Math.abs(boxes[2].top - boxes[3].top)).toBeLessThanOrEqual(1);
  }
  for (const box of boxes) {
    expect(box.scrollWidth).toBeLessThanOrEqual(box.clientWidth + 1);
    expect(box.left).toBeGreaterThanOrEqual(-0.5);
    expect(box.right).toBeLessThanOrEqual(390.5);
  }
  const gridHeight = await stats.evaluate((element) => element.getBoundingClientRect().height);
  expect(gridHeight).toBeLessThan(340);
  await assertNoHorizontalOverflow(page, 'mobile compact reports stats');
});

test('12-month cashflow trend card renders in reports with desktop and mobile parity', async ({
  page,
}) => {
  await page.setViewportSize({ width: 1440, height: 900 });
  const today = kolkataToday();
  const monthKey = today.slice(0, 7);
  await page.route('**/api/v1/expenses/summary**', (route) => {
    const url = new URL(route.request().url());
    const isTarget = url.searchParams.get('month') === monthKey;
    return route.fulfill({
      contentType: 'application/json',
      body: JSON.stringify({
        month: url.searchParams.get('month'),
        income_paise: isTarget ? 10_000_000 : 0,
        spent_paise: isTarget ? 4_000_000 : 0,
        needs_paise: isTarget ? 4_000_000 : 0,
        wants_paise: 0,
        uncategorized_paise: 0,
        cash_in_hand_paise: isTarget ? 6_000_000 : 0,
        cash_in_hand_pct: isTarget ? 60 : null,
        invested_paise: 0,
        invested_pct: null,
        loan_repayment_paise: 0,
        loan_repayment_pct: null,
        insurance_paise: 0,
        insurance_pct: null,
        excluded_investment_paise: 0,
        excluded_loan_paise: 0,
        excluded_other_paise: 0,
        expense_count: isTarget ? 1 : 0,
        by_category: [],
        top_categories: [],
      }),
    });
  });
  await page.route('**/api/v1/income', (route) =>
    route.fulfill({
      contentType: 'application/json',
      body: JSON.stringify([{ month: monthKey, take_home_paise: 10_000_000, owner: null }]),
    }),
  );
  await page.route('**/api/v1/income/entries**', (route) =>
    route.fulfill({
      contentType: 'application/json',
      body: JSON.stringify([]),
    }),
  );
  await page.goto('/expenses');
  await page
    .getByRole('group', { name: 'Expense sections' })
    .getByRole('button', { name: 'Reports' })
    .click();
  const cashflowCard = page.locator('.exp-cashflow-card');
  await expect(cashflowCard).toBeVisible();
  await expect(cashflowCard.getByRole('heading', { name: '12-month cashflow' })).toBeVisible();
  await expect(cashflowCard).toContainText('Avg monthly spend');
  await expect(cashflowCard).toContainText('60.0%');
  await expect(cashflowCard.getByRole('group', { name: 'Include in outflow' })).toBeVisible();
  await expect(cashflowCard.getByRole('button', { name: 'Loan EMIs' })).toHaveAttribute('aria-pressed', 'true');
  await expect(cashflowCard.getByRole('button', { name: 'Insurance' })).toHaveAttribute('aria-pressed', 'true');
  await expect(cashflowCard.getByRole('button', { name: /Investments/ })).toHaveAttribute('aria-pressed', 'false');
  await assertNoHorizontalOverflow(page, 'desktop cashflow trend');

  await page.setViewportSize({ width: 390, height: 844 });
  await expect(cashflowCard).toBeVisible();
  await assertNoHorizontalOverflow(page, 'mobile cashflow trend');
});
