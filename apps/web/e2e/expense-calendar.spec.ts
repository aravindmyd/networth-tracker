import {
  apiPost,
  assertNoHorizontalOverflow,
  E2E_NAME,
  expect,
  formatInr,
  test,
  uniqueSuffix,
} from './support';

async function browserToday(page: import('@playwright/test').Page): Promise<string> {
  return page.evaluate(() => {
    const parts = new Intl.DateTimeFormat('en-CA', {
      timeZone: 'Asia/Kolkata',
      year: 'numeric',
      month: '2-digit',
      day: '2-digit',
    }).formatToParts(new Date());
    const value = (type: string) => parts.find((part) => part.type === type)?.value ?? '';
    return `${value('year')}-${value('month')}-${value('day')}`;
  });
}

for (const viewport of [
  { name: 'desktop', width: 1440, height: 1000 },
  { name: 'mobile', width: 390, height: 844 },
]) {
  test(`calendar supports daily entry, week view, keyboard navigation and edits on ${viewport.name}`, async ({
    page,
  }) => {
    await page.setViewportSize({ width: viewport.width, height: viewport.height });
    await page.goto('/expenses');
    await expect(page.getByRole('heading', { name: 'Spending calendar' })).toBeVisible();
    await expect(page.getByRole('heading', { name: 'Money flow' })).toHaveCount(0);

    const calendarView = page.getByRole('group', { name: 'Calendar view' });
    const monthButton = calendarView.getByRole('button', { name: 'Month', exact: true });
    const weekButton = calendarView.getByRole('button', { name: 'Week', exact: true });
    await expect(monthButton).toHaveAttribute('aria-pressed', 'true');
    const initialDayCount = await page.locator('.exp-calendar-grid button[data-date]').count();
    expect(initialDayCount).toBeGreaterThanOrEqual(28);
    expect(initialDayCount % 7).toBe(0);

    // Roving tabindex: only the selected day is in the calendar's page tab order.
    await expect(page.locator('.exp-calendar-grid button[data-date][tabindex="0"]')).toHaveCount(1);
    await expect(
      page.locator('.exp-calendar-grid button[data-date][aria-pressed="true"]'),
    ).toHaveAttribute('tabindex', '0');
    await expect(
      page.locator('.exp-calendar-grid button[data-date][tabindex="-1"]'),
    ).toHaveCount(initialDayCount - 1);

    // Selecting an adjacent-month day changes the month and restores keyboard focus.
    let outsideDay = page.locator('.exp-calendar-grid button[data-date].is-outside').first();
    if ((await outsideDay.count()) === 0) {
      await page.getByRole('button', { name: 'Next month' }).click();
      outsideDay = page.locator('.exp-calendar-grid button[data-date].is-outside').first();
    }
    const outsideDate = await outsideDay.getAttribute('data-date');
    expect(outsideDate).toBeTruthy();
    await outsideDay.click();
    const restoredDay = page.locator(`button[data-date="${outsideDate}"]`);
    await expect(restoredDay).toHaveAttribute('aria-pressed', 'true');
    await expect(restoredDay).toHaveAttribute('tabindex', '0');
    await expect(restoredDay).toBeFocused();
    await expect(page.locator('.exp-calendar-grid button[data-date][tabindex="0"]')).toHaveCount(1);
    await page.getByRole('button', { name: 'Today', exact: true }).click();
    await expect(page.locator('button[data-date][aria-current="date"]')).toHaveAttribute(
      'aria-pressed',
      'true',
    );

    // Navigate to the previous month and choose day 15 for isolated entries.
    await page.getByRole('button', { name: 'Previous month' }).click();
    const firstDate = await page
      .locator('.exp-calendar-grid button[data-date]:not(.is-outside)')
      .evaluateAll((buttons) => {
        const match = buttons.find((button) => button.getAttribute('data-date')?.endsWith('-15'));
        return match?.getAttribute('data-date') ?? null;
      });
    expect(firstDate).toBeTruthy();
    const firstDayButton = page.locator(`button[data-date="${firstDate}"]`);
    await firstDayButton.click();
    await expect(firstDayButton).toHaveAttribute('aria-pressed', 'true');

    // Keyboard navigation moves focus between calendar days and Enter selects one.
    await firstDayButton.focus();
    await page.keyboard.press('ArrowRight');
    const focusedDate = await page.evaluate(() =>
      document.activeElement?.getAttribute('data-date'),
    );
    expect(focusedDate).toBeTruthy();
    expect(focusedDate).not.toBe(firstDate);
    await page.keyboard.press('Enter');
    await expect(page.locator(`button[data-date="${focusedDate}"]`)).toHaveAttribute(
      'aria-pressed',
      'true',
    );
    await firstDayButton.click();
    await expect(firstDayButton).toHaveAttribute('aria-pressed', 'true');

    const firstLabel = `Calendar lunch ${uniqueSuffix()}`;
    const firstCategory = `Calendar food ${uniqueSuffix()}`;
    await page.getByRole('button', { name: /^Add expense for / }).click();
    const addDialog = page.getByRole('dialog', { name: 'Add expense' });
    await expect(addDialog).toBeVisible();
    await expect(addDialog.locator('#exp-date')).toHaveValue(firstDate ?? '');
    await addDialog.locator('#exp-label').fill(firstLabel);
    await addDialog.locator('#exp-amount').fill('250');
    await addDialog.locator('#exp-category').fill(firstCategory);
    await addDialog.getByRole('option', { name: `+ Add "${firstCategory}"` }).click();
    await addDialog.getByRole('button', { name: 'Add expense' }).click();
    await expect(addDialog).toBeHidden();

    const firstRow = page.locator('.exp-day-panel .exp-day-row', { hasText: firstLabel });
    await expect(firstRow).toBeVisible();
    await expect(firstRow).toContainText('₹250');
    await expect(firstDayButton).toHaveAttribute('aria-label', /spent/);
    await expect(firstDayButton).not.toHaveAttribute('aria-label', /no spending/);

    // Week view shows seven days, keeps the selected date and allows dated entry.
    await weekButton.click();
    await expect(weekButton).toHaveAttribute('aria-pressed', 'true');
    await expect(page.locator('.exp-calendar-grid button[data-date]')).toHaveCount(7);
    await expect(page.locator(`button[data-date="${firstDate}"]`)).toHaveAttribute(
      'aria-pressed',
      'true',
    );
    const weekLabel = page.locator('.exp-month-label');
    const firstWeekLabel = await weekLabel.textContent();
    await page.getByRole('button', { name: 'Next week' }).click();
    await expect(weekLabel).not.toHaveText(firstWeekLabel ?? '');
    await page.getByRole('button', { name: 'Previous week' }).click();
    await expect(weekLabel).toHaveText(firstWeekLabel ?? '');

    const nextDate = await page
      .locator('.exp-calendar-grid button[data-date]')
      .evaluateAll((buttons) => {
        const index = buttons.findIndex(
          (button) => button.getAttribute('aria-pressed') === 'true',
        );
        return buttons[Math.min(index + 1, buttons.length - 1)]?.getAttribute('data-date') ?? null;
      });
    expect(nextDate).toBeTruthy();
    await page.locator(`button[data-date="${nextDate}"]`).click();
    const secondLabel = `Calendar coffee ${uniqueSuffix()}`;
    await page.getByRole('button', { name: /^Add expense for / }).click();
    const secondDialog = page.getByRole('dialog', { name: 'Add expense' });
    await expect(secondDialog.locator('#exp-date')).toHaveValue(nextDate ?? '');
    await secondDialog.locator('#exp-label').fill(secondLabel);
    await secondDialog.locator('#exp-amount').fill('99');
    await secondDialog.getByRole('button', { name: 'Add expense' }).click();
    await expect(secondDialog).toBeHidden();
    await expect(page.locator('.exp-day-panel .exp-day-row', { hasText: secondLabel })).toBeVisible();

    // Edit and remove stay available from the selected-day list.
    await page.locator(`button[data-date="${firstDate}"]`).click();
    await expect(firstRow).toBeVisible();
    await page.getByRole('button', { name: `Edit ${firstLabel}` }).click();
    const editDialog = page.getByRole('dialog', { name: 'Edit expense' });
    await expect(editDialog).toBeVisible();
    await editDialog.locator('#exp-amount').fill('300');
    await editDialog.getByRole('button', { name: 'Save changes' }).click();
    await expect(editDialog).toBeHidden();
    await expect(firstRow).toContainText('₹300');

    await page.getByRole('button', { name: `Remove ${firstLabel}` }).click();
    await expect(page.getByRole('heading', { name: 'Remove this expense?' })).toBeVisible();
    await page.getByRole('button', { name: 'Remove expense' }).click();
    await expect(page.getByRole('heading', { name: 'Remove this expense?' })).toHaveCount(0);
    await expect(firstRow).toHaveCount(0);

    // Today returns the anchor to the current date.
    await page.getByRole('button', { name: 'Today', exact: true }).click();
    const todayButton = page.locator('button[data-date][aria-current="date"]');
    await expect(todayButton).toHaveAttribute('aria-pressed', 'true');
    await monthButton.click();
    await expect(monthButton).toHaveAttribute('aria-pressed', 'true');

    await assertNoHorizontalOverflow(page, `${viewport.name} expense calendar`);
  });
}

test('recorded loan payments appear on their payment date and are clearly marked', async ({
  page,
}) => {
  const today = await browserToday(page);
  const loanName = `Calendar Loan ${uniqueSuffix()}`;
  const loanResponse = await apiPost(page, '/api/v1/loans', {
    type: 'personal',
    name: loanName,
    owner: E2E_NAME,
    principal_paise: 12_000_000,
    annual_rate_pct: '12',
    tenure_months: 12,
  });
  expect(loanResponse.ok(), await loanResponse.text()).toBeTruthy();
  const loan = (await loanResponse.json()) as { id: number };
  const paymentAmount = 1_234_500;
  const paymentResponse = await apiPost(page, `/api/v1/loans/${loan.id}/payments`, {
    amount_paise: paymentAmount,
    on: today,
    mode: 'UPI',
    note: 'Calendar EMI',
  });
  expect(paymentResponse.ok(), await paymentResponse.text()).toBeTruthy();

  await page.goto('/expenses');
  await expect(page.getByRole('heading', { name: 'Spending calendar' })).toBeVisible();
  const loanRow = page.locator('.exp-day-panel .exp-day-row-loan', { hasText: loanName });
  await expect(loanRow).toBeVisible();
  await expect(loanRow.getByText('Loan payment')).toBeVisible();
  await expect(loanRow).toContainText(formatInr(paymentAmount));
  await expect(loanRow.getByRole('link', { name: 'View loan' })).toHaveAttribute(
    'href',
    `/loans/${loan.id}`,
  );
  await expect(loanRow.getByRole('button', { name: /^Edit / })).toHaveCount(0);
});

test('hidden loan-bucket category names are not offered for inline creation', async ({
  page,
}) => {
  const loanCategoryName = `Loan bucket ${uniqueSuffix()}`;
  const categoryResponse = await apiPost(page, '/api/v1/expense-categories', {
    name: loanCategoryName,
    bucket: 'loan',
  });
  expect(categoryResponse.ok(), await categoryResponse.text()).toBeTruthy();

  await page.goto('/expenses?new=1');
  const add = page.getByRole('dialog', { name: 'Add expense' });
  await expect(add).toBeVisible();
  await add.locator('#exp-category').fill(loanCategoryName);
  const categoryOptions = add
    .getByRole('listbox', { name: 'Expense categories' })
    .getByRole('option');
  await expect(categoryOptions).toHaveCount(1);
  await expect(categoryOptions.first()).toContainText('Uncategorized');
  await expect(
    add.getByRole('option', { name: `+ Add "${loanCategoryName}"` }),
  ).toHaveCount(0);
  await expect(add.getByText('No matching categories.')).toBeVisible();
});

test('calendar totals failure is explicit and retryable', async ({ page }) => {
  await page.route('**/api/v1/expenses/calendar/totals**', (route) =>
    route.fulfill({
      status: 400,
      contentType: 'application/json',
      body: JSON.stringify({ detail: 'Calendar unavailable' }),
    }),
  );
  await page.goto('/expenses');
  await expect(page.getByText('Calendar unavailable')).toBeVisible();
  await expect(page.getByText('Total unavailable')).toBeVisible();
  await expect(page.getByText('No spending recorded in this period yet.')).toHaveCount(0);
  await page.unroute('**/api/v1/expenses/calendar/totals**');
  await page.getByRole('button', { name: 'Try again' }).click();
  await expect(page.getByText('Calendar unavailable')).toHaveCount(0);
  await expect(page.locator('button[data-date]').first()).not.toHaveAttribute(
    'aria-label',
    /total unavailable/,
  );
});

test('selected-day entries failure is explicit and retryable without hiding totals', async ({
  page,
}) => {
  await page.route('**/api/v1/expenses/calendar/entries**', (route) =>
    route.fulfill({
      status: 400,
      contentType: 'application/json',
      body: JSON.stringify({ detail: 'Entries unavailable' }),
    }),
  );
  await page.goto('/expenses');
  await expect(page.getByRole('heading', { name: 'Spending calendar' })).toBeVisible();
  await expect(page.getByText('Entries unavailable')).toBeVisible();
  await page.unroute('**/api/v1/expenses/calendar/entries**');
  await page.getByRole('button', { name: 'Try again' }).click();
  await expect(page.getByText('Entries unavailable')).toHaveCount(0);
  await expect(page.locator('.exp-day-panel')).not.toHaveText(/Loading day entries/);
});
