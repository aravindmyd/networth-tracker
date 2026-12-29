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


async function seedExpense(
  page: import('@playwright/test').Page,
  options: { on: string; label: string; amountPaise: number; note?: string },
): Promise<void> {
  const response = await apiPost(page, '/api/v1/expenses', {
    on: options.on,
    label: options.label,
    amount_paise: options.amountPaise,
    owner: E2E_NAME,
    payment_method: 'upi',
    note: options.note ?? null,
  });
  expect(response.ok(), await response.text()).toBeTruthy();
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


test('desktop full-view workspace shows calendar beside selected-day list', async ({ page }) => {
  await page.setViewportSize({ width: 1440, height: 1000 });
  const today = await browserToday(page);
  const label = `Desktop layout ${uniqueSuffix()}`;
  await seedExpense(page, { on: today, label, amountPaise: 124000 });
  await page.goto('/expenses');
  await expect(page.getByRole('heading', { name: 'Spending calendar' })).toBeVisible();
  await expect(page.getByRole('heading', { name: 'Money flow' })).toHaveCount(0);

  const boxes = await page.evaluate(() => {
    const rect = (selector: string) => {
      const box = document.querySelector(selector)?.getBoundingClientRect();
      if (!box) throw new Error(`Missing ${selector}`);
      return { left: box.left, right: box.right, top: box.top, bottom: box.bottom, width: box.width, height: box.height };
    };
    return { calendar: rect('.exp-calendar-panel'), day: rect('.exp-day-panel') };
  });
  expect(boxes.calendar.left).toBeLessThan(boxes.day.left);
  expect(boxes.calendar.width).toBeGreaterThan(500);
  expect(boxes.day.width).toBeGreaterThanOrEqual(340);
  expect(boxes.day.width).toBeLessThanOrEqual(381);

  const cellMinHeight = await page
    .locator('.exp-calendar-grid button[data-date]')
    .evaluateAll((buttons) =>
      Math.min(...buttons.slice(0, 7).map((button) => button.getBoundingClientRect().height)),
    );
  expect(cellMinHeight).toBeGreaterThanOrEqual(90);

  await expect(page.locator('.exp-day-panel .exp-day-row', { hasText: label })).toBeVisible();
  await expect(page.getByRole('button', { name: /^Add expense for / })).toHaveCount(1);
  await expect(page.locator('.exp-day-add')).toBeVisible();
  await expect(page.locator('.exp-fab')).toBeHidden();
  await assertNoHorizontalOverflow(page, 'desktop split layout');
});

test('desktop selecting a date prefills add expense without opening the sheet', async ({ page }) => {
  await page.setViewportSize({ width: 1440, height: 1000 });
  await page.goto('/expenses');
  await page.getByRole('button', { name: 'Previous month' }).click();
  const dateIso = await page
    .locator('.exp-calendar-grid button[data-date]:not(.is-outside)')
    .evaluateAll((buttons) => {
      const match = buttons.find((button) => button.getAttribute('data-date')?.endsWith('-15'));
      return match?.getAttribute('data-date') ?? null;
    });
  expect(dateIso).toBeTruthy();
  const dayButton = page.locator(`button[data-date="${dateIso}"]`);
  await dayButton.click();
  await expect(dayButton).toHaveAttribute('aria-pressed', 'true');
  await expect(page.getByRole('dialog', { name: 'Add expense' })).toHaveCount(0);
  await expect(page.locator('#exp-day-heading')).toHaveAttribute(
    'aria-label',
    new RegExp(`\\b${Number(dateIso!.slice(8, 10))}\\b`),
  );
  await expect(page.locator('.exp-day-total')).toContainText(/spent|Total unavailable/);

  const addButton = page.locator('.exp-day-add');
  await expect(addButton).toHaveAttribute('aria-label', /^Add expense for /);
  await addButton.click();
  const addDialog = page.getByRole('dialog', { name: 'Add expense' });
  await expect(addDialog).toBeVisible();
  await expect(addDialog.locator('#exp-date')).toHaveValue(dateIso!);

  const label = `Desktop prefilled ${uniqueSuffix()}`;
  const category = `Desktop prefilled cat ${uniqueSuffix()}`;
  await addDialog.locator('#exp-label').fill(label);
  await addDialog.locator('#exp-amount').fill('321');
  await addDialog.locator('#exp-category').fill(category);
  await addDialog.getByRole('option', { name: `+ Add "${category}"` }).click();
  await addDialog.getByRole('button', { name: 'Add expense' }).click();
  await expect(addDialog).toBeHidden();
  await expect(page.getByText('Expense added.')).toBeVisible();

  const row = page.locator('.exp-day-panel .exp-day-row', { hasText: label });
  await expect(row).toBeVisible();
  await expect(row).toContainText('₹321');
  await expect(dayButton).toHaveAttribute('aria-label', /spent/);
  await expect(dayButton).not.toHaveAttribute('aria-label', /no spending/);
  await expect(addButton).toBeFocused();
  await assertNoHorizontalOverflow(page, 'desktop add prefilled');
});

test('tablet layout stacks calendar and day panel without a floating add button', async ({ page }) => {
  await page.setViewportSize({ width: 1024, height: 768 });
  await page.goto('/expenses');
  await expect(page.getByRole('heading', { name: 'Spending calendar' })).toBeVisible();
  const boxes = await page.evaluate(() => {
    const rect = (selector: string) => {
      const box = document.querySelector(selector)?.getBoundingClientRect();
      if (!box) throw new Error(`Missing ${selector}`);
      return { left: box.left, top: box.top, bottom: box.bottom, width: box.width };
    };
    return { calendar: rect('.exp-calendar-panel'), day: rect('.exp-day-panel') };
  });
  expect(boxes.day.top).toBeGreaterThanOrEqual(boxes.calendar.bottom - 1);
  expect(boxes.day.left).toBeCloseTo(boxes.calendar.left, 0);
  await expect(page.locator('.exp-fab')).toBeHidden();
  await expect(page.locator('.exp-day-add')).toBeVisible();
  await expect(page.locator('.exp-tray-toggle')).toBeHidden();
  const dayPosition = await page
    .locator('.exp-day-panel')
    .evaluate((element) => getComputedStyle(element).position);
  expect(dayPosition).not.toBe('fixed');
  await assertNoHorizontalOverflow(page, 'tablet stacked layout');
});

test('mobile calendar uses compact cells, docked day tray and floating add button', async ({ page }) => {
  await page.setViewportSize({ width: 390, height: 844 });
  const today = await browserToday(page);
  const label = `Mobile tray ${uniqueSuffix()}`;
  await seedExpense(page, { on: today, label, amountPaise: 86000 });
  await page.goto('/expenses');
  await expect(page.getByRole('heading', { name: 'Spending calendar' })).toBeVisible();
  await assertNoHorizontalOverflow(page, 'mobile calendar');

  const cellSizes = await page
    .locator('.exp-calendar-grid button[data-date]')
    .evaluateAll((buttons) =>
      buttons.slice(0, 7).map((button) => {
        const box = button.getBoundingClientRect();
        return { width: box.width, height: box.height };
      }),
    );
  for (const size of cellSizes) {
    expect(size.width).toBeGreaterThanOrEqual(44);
    expect(size.height).toBeGreaterThanOrEqual(48);
  }

  const trayBox = await page.locator('.exp-day-panel').boundingBox();
  const navBox = await page.locator('.mnav').boundingBox();
  expect(trayBox).toBeTruthy();
  expect(navBox).toBeTruthy();
  expect(trayBox!.y + trayBox!.height).toBeLessThanOrEqual(navBox!.y + 1);
  expect(Math.abs(trayBox!.y + trayBox!.height - navBox!.y)).toBeLessThanOrEqual(2);
  const trayPosition = await page
    .locator('.exp-day-panel')
    .evaluate((element) => getComputedStyle(element).position);
  expect(trayPosition).toBe('fixed');

  await expect(page.locator('.exp-day-panel')).not.toHaveClass(/is-expanded/);
  await expect(page.locator('.exp-day-body')).toBeHidden();
  await expect(page.locator('.exp-day-total')).toContainText('spent');
  await expect(page.locator('.exp-day-total')).toContainText('Tap to view');
  const fab = page.locator('.exp-fab');
  await expect(fab).toBeVisible();
  await expect(fab).toHaveAttribute('aria-label', /^Add expense for /);
  await expect(page.locator('.exp-day-add')).toBeHidden();
  await expect(page.getByRole('button', { name: /^Add expense for / })).toHaveCount(1);

  const todayButton = page.locator(`button[data-date="${today}"]`);
  await todayButton.click();
  await expect(todayButton).toHaveAttribute('aria-pressed', 'true');
  await expect(page.locator('.exp-day-panel')).toHaveClass(/is-expanded/);
  const toggle = page.locator('.exp-tray-toggle');
  await expect(toggle).toHaveAttribute('aria-expanded', 'true');
  await expect(page.locator('.exp-day-body')).toBeVisible();
  await expect(page.locator('.exp-day-date-short')).toBeVisible();
  await expect(page.locator('#exp-day-heading')).toHaveAttribute('aria-label', /\d{4}/);
  await expect(page.locator('.exp-day-panel .exp-day-row', { hasText: label })).toBeVisible();
  await expect(page.locator('.exp-day-total')).toContainText('spent');
  await assertNoHorizontalOverflow(page, 'mobile expanded tray');

  await toggle.click();
  await expect(toggle).toHaveAttribute('aria-expanded', 'false');
  await expect(toggle).toHaveAttribute('aria-label', 'Expand selected day');
  await expect(page.locator('.exp-day-body')).toBeHidden();
  await expect(page.locator('.exp-day-total')).toContainText('spent');
  await expect(page.locator('.exp-day-total')).toContainText('Tap to view');
  await toggle.click();
  await expect(toggle).toHaveAttribute('aria-expanded', 'true');
  await expect(page.locator('.exp-day-body')).toBeVisible();

  const sections = page.getByRole('group', { name: 'Expense sections' });
  await sections.getByRole('button', { name: 'Reports' }).click();
  await expect(page.getByRole('heading', { name: 'Money flow' })).toBeVisible();
  await expect(page.locator('.exp-day-panel')).toHaveCount(0);
  await expect(page.locator('.exp-fab')).toHaveCount(0);
  await expect(page.locator('.mnav')).toBeVisible();
  await sections.getByRole('button', { name: 'Expenses', exact: true }).click();
  await expect(page.locator('.exp-day-panel')).toBeVisible();
  await expect(page.locator('.exp-fab')).toBeVisible();
  await expect(page.locator(`button[data-date="${today}"]`)).toHaveAttribute(
    'aria-pressed',
    'true',
  );
  await assertNoHorizontalOverflow(page, 'mobile after reports');
});

test('mobile floating add opens prefilled expense sheet and returns focus to the FAB', async ({
  page,
}) => {
  await page.setViewportSize({ width: 390, height: 844 });
  const today = await browserToday(page);
  await page.goto('/expenses');
  const todayButton = page.locator(`button[data-date="${today}"]`);
  await todayButton.click();
  const fab = page.locator('.exp-fab');
  await expect(fab).toBeVisible();
  await fab.click();
  const dialog = page.getByRole('dialog', { name: 'Add expense' });
  await expect(dialog).toBeVisible();
  await expect(dialog.locator('#exp-date')).toHaveValue(today);
  const zIndexes = await page.evaluate(() => ({
    backdrop: Number(getComputedStyle(document.querySelector('.sheet-backdrop')!).zIndex),
    tray: Number(getComputedStyle(document.querySelector('.exp-day-panel')!).zIndex),
  }));
  expect(zIndexes.backdrop).toBeGreaterThan(zIndexes.tray);

  await page.keyboard.press('Escape');
  await expect(dialog).toBeHidden();
  await expect(fab).toBeFocused();
  await expect(todayButton).toHaveAttribute('aria-pressed', 'true');
  await expect(page.locator('.exp-day-panel')).toHaveClass(/is-expanded/);

  await fab.click();
  await expect(dialog).toBeVisible();
  const label = `Mobile fab ${uniqueSuffix()}`;
  await dialog.locator('#exp-label').fill(label);
  await dialog.locator('#exp-amount').fill('123');
  await dialog.getByRole('button', { name: 'Add expense' }).click();
  await expect(dialog).toBeHidden();
  await expect(page.getByText('Expense added.')).toBeVisible();
  await expect(page.locator('.exp-day-panel')).toHaveClass(/is-expanded/);
  const row = page.locator('.exp-day-panel .exp-day-row', { hasText: label });
  await expect(row).toBeVisible();
  await expect(row).toContainText('₹123');
  await expect(page.locator('.exp-day-total')).toContainText('spent');
  await expect(fab).toBeFocused();
  await assertNoHorizontalOverflow(page, 'mobile add flow');
});

test('mobile filters disclosure opens selects and clears active filters', async ({ page }) => {
  await page.setViewportSize({ width: 390, height: 844 });
  const categoryName = `Mobile filter cat ${uniqueSuffix()}`;
  const categoryResponse = await apiPost(page, '/api/v1/expense-categories', {
    name: categoryName,
    bucket: 'wants',
  });
  expect(categoryResponse.ok(), await categoryResponse.text()).toBeTruthy();

  await page.goto('/expenses');
  const search = page.getByRole('searchbox', { name: 'Search expenses' });
  await expect(search).toBeVisible();
  const filtersButton = page.locator('.exp-filters-toggle');
  await expect(filtersButton).toHaveAttribute('aria-expanded', 'false');
  await expect(page.getByLabel('Filter by category')).toBeHidden();
  await filtersButton.click();
  await expect(filtersButton).toHaveAttribute('aria-expanded', 'true');
  await expect(page.getByLabel('Filter by category')).toBeVisible();
  await expect(page.getByLabel('Filter by bucket')).toBeVisible();
  await expect(page.getByLabel('Filter by payment method')).toBeVisible();

  await page.getByLabel('Filter by category').selectOption({ label: categoryName });
  await expect(page.locator('.exp-filter-count')).toHaveText('1');
  await expect(filtersButton).toHaveAttribute('aria-label', /Filters, 1 active/);
  await expect(page.locator('.exp-clear-filters')).toBeVisible();

  const missing = `No such expense ${uniqueSuffix()}`;
  await search.fill(missing);
  await expect(page.getByText('No spending matches these filters in this period.')).toBeVisible();
  await page.locator(`button[data-date]`).first().click();
  await expect(page.locator('.exp-day-empty-wrap')).toContainText('No expenses match these filters');
  const emptyClear = page.locator('.exp-day-empty-wrap').getByRole('button', { name: 'Clear filters' });
  await expect(emptyClear).toBeVisible();
  await emptyClear.click();
  await expect(search).toHaveValue('');
  await expect(page.getByLabel('Filter by category')).toHaveValue('');
  await expect(page.locator('.exp-filter-count')).toHaveCount(0);
  await expect(filtersButton).toHaveAttribute('aria-label', 'Filters');
  await expect(page.locator('.exp-clear-filters')).toHaveCount(0);
  await assertNoHorizontalOverflow(page, 'mobile filters');
});

test('mobile totals and entries failures stay explicit and retryable', async ({ page }) => {
  await page.setViewportSize({ width: 390, height: 844 });
  await page.route('**/api/v1/expenses/calendar/totals**', (route) =>
    route.fulfill({
      status: 400,
      contentType: 'application/json',
      body: JSON.stringify({ detail: 'Calendar unavailable' }),
    }),
  );
  await page.goto('/expenses');
  await expect(page.getByText('Calendar unavailable')).toBeVisible();
  await expect(page.locator('.exp-day-total')).toContainText('Total unavailable');
  await expect(page.getByText('No spending recorded in this period yet.')).toHaveCount(0);
  await expect(page.locator('button[data-date]').first()).toHaveAttribute(
    'aria-label',
    /total unavailable/,
  );
  await page.unroute('**/api/v1/expenses/calendar/totals**');
  await page.getByRole('button', { name: 'Try again' }).click();
  await expect(page.getByText('Calendar unavailable')).toHaveCount(0);
  await expect(page.locator('button[data-date]').first()).not.toHaveAttribute(
    'aria-label',
    /total unavailable/,
  );
  await assertNoHorizontalOverflow(page, 'mobile totals error');

  await page.route('**/api/v1/expenses/calendar/entries**', (route) =>
    route.fulfill({
      status: 400,
      contentType: 'application/json',
      body: JSON.stringify({ detail: 'Entries unavailable' }),
    }),
  );
  await page.reload();
  await expect(page.getByText('Calendar unavailable')).toHaveCount(0);
  const today = await browserToday(page);
  await page.locator(`button[data-date="${today}"]`).click();
  await expect(page.locator('.exp-day-panel')).toHaveClass(/is-expanded/);
  await expect(page.locator('.exp-day-body')).toContainText('Entries unavailable');
  await page.unroute('**/api/v1/expenses/calendar/entries**');
  await page.locator('.exp-day-body').getByRole('button', { name: 'Try again' }).click();
  await expect(page.locator('.exp-day-body')).not.toContainText('Entries unavailable');
  await expect(page.locator('.exp-day-panel')).not.toContainText('Loading day entries');
  await assertNoHorizontalOverflow(page, 'mobile entries error');
});

test('desktop load-more failure keeps existing rows and retries the same cursor', async ({
  page,
}) => {
  await page.setViewportSize({ width: 1440, height: 1000 });
  const today = await browserToday(page);
  let cursorCalls = 0;
  await page.route('**/api/v1/expenses/calendar/entries**', async (route) => {
    const cursor = new URL(route.request().url()).searchParams.get('cursor');
    if (!cursor) {
      await route.fulfill({
        status: 200,
        contentType: 'application/json',
        body: JSON.stringify({
          items: [
            {
              kind: 'expense',
              id: 9001,
              on: today,
              label: 'Paged row one',
              amount_paise: 1000,
              owner: E2E_NAME,
              category_id: null,
              payment_method: 'upi',
              credit_card_id: null,
              note: null,
              loan_id: null,
            },
          ],
          next_cursor: 'cursor-1',
        }),
      });
      return;
    }
    cursorCalls += 1;
    if (cursorCalls === 1) {
      await route.fulfill({
        status: 400,
        contentType: 'application/json',
        body: JSON.stringify({ detail: 'Load more failed' }),
      });
      return;
    }
    await route.fulfill({
      status: 200,
      contentType: 'application/json',
      body: JSON.stringify({
        items: [
          {
            kind: 'expense',
            id: 9002,
            on: today,
            label: 'Paged row two',
            amount_paise: 2000,
            owner: E2E_NAME,
            category_id: null,
            payment_method: 'upi',
            credit_card_id: null,
            note: null,
            loan_id: null,
          },
        ],
        next_cursor: null,
      }),
    });
  });
  await page.goto('/expenses');
  const panel = page.locator('.exp-day-panel');
  await expect(panel.getByText('Paged row one')).toBeVisible();
  await panel.getByRole('button', { name: 'Load more' }).click();
  await expect(panel.getByText("Couldn't load more")).toBeVisible();
  await expect(panel.getByText('Paged row one')).toBeVisible();
  await expect(panel.getByText('Paged row two')).toHaveCount(0);
  await page.locator('.exp-load-more-error').getByRole('button', { name: 'Try again' }).click();
  await expect(panel.getByText('Paged row two')).toBeVisible();
  await expect(panel.getByText("Couldn't load more")).toHaveCount(0);
  await expect(panel.getByRole('button', { name: 'Load more' })).toHaveCount(0);
  await expect(panel.locator('.exp-day-total')).toContainText('2 entries');
  await assertNoHorizontalOverflow(page, 'desktop load more retry');
});

test('calendar totals loading keeps the grid interactive without claiming zero spending', async ({
  page,
}) => {
  await page.setViewportSize({ width: 1440, height: 1000 });
  let releaseTotals!: () => void;
  const totalsGate = new Promise<void>((resolve) => {
    releaseTotals = resolve;
  });
  await page.route('**/api/v1/expenses/calendar/totals**', async (route) => {
    await totalsGate;
    await route.continue();
  });
  await page.goto('/expenses');
  await expect(page.getByText('Loading calendar totals…')).toBeVisible();
  await expect(page.locator('.exp-day-total')).toContainText('Loading total…');
  await expect(page.locator('.exp-calendar-empty-note')).toHaveCount(0);
  await expect(page.locator('button[data-date]').first()).toHaveAttribute(
    'aria-label',
    /total unavailable/,
  );
  const day = page.locator('.exp-calendar-grid button[data-date]:not(.is-outside)').nth(5);
  await day.click();
  await expect(day).toHaveAttribute('aria-pressed', 'true');
  releaseTotals();
  await expect(page.getByText('Loading calendar totals…')).toHaveCount(0);
  await expect(page.locator('.exp-day-total')).not.toContainText('Loading total…');
  await assertNoHorizontalOverflow(page, 'desktop loading totals');
});
