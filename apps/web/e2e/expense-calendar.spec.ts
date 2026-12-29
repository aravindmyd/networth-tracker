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


function shiftMonthKeyValue(monthKey: string, delta: number): string {
  const [year, month] = monthKey.split('-').map(Number);
  const total = year * 12 + (month - 1) + delta;
  const nextYear = Math.floor(total / 12);
  const nextMonth = (total % 12) + 1;
  return `${nextYear}-${String(nextMonth).padStart(2, '0')}`;
}

function firstWeekDates(monthKey: string): [string, string, string] {
  const [year, month] = monthKey.split('-').map(Number);
  const first = new Date(Date.UTC(year, month - 1, 1));
  const offset = (first.getUTCDay() + 6) % 7;
  const monday = 1 + ((7 - offset) % 7);
  const iso = (day: number) => `${monthKey}-${String(day).padStart(2, '0')}`;
  return [iso(monday), iso(monday + 2), iso(monday + 4)];
}

async function expectInViewportAndHitTestable(
  page: import('@playwright/test').Page,
  locator: import('@playwright/test').Locator,
): Promise<void> {
  await expect(locator).toBeVisible();
  const box = await locator.boundingBox();
  const viewport = page.viewportSize();
  expect(box).toBeTruthy();
  expect(viewport).toBeTruthy();
  expect(box!.x).toBeGreaterThanOrEqual(-0.5);
  expect(box!.y).toBeGreaterThanOrEqual(-0.5);
  expect(box!.x + box!.width).toBeLessThanOrEqual(viewport!.width + 0.5);
  expect(box!.y + box!.height).toBeLessThanOrEqual(viewport!.height + 0.5);
  const hitTestable = await locator.evaluate((element) => {
    const rect = element.getBoundingClientRect();
    const target = document.elementFromPoint(
      rect.left + rect.width / 2,
      rect.top + rect.height / 2,
    );
    return Boolean(
      target && (target === element || (target instanceof Node && element.contains(target))),
    );
  });
  expect(hitTestable).toBe(true);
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
    const isMobile = viewport.width <= 768;
    await (isMobile ? page.locator('.exp-fab') : page.locator('.exp-head-add')).click();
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
    await (isMobile ? page.locator('.exp-fab') : page.locator('.exp-head-add')).click();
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

    const removeButton = page.getByRole('button', { name: `Remove ${firstLabel}` });
    await removeButton.click();
    const removeDialog = page.getByRole('dialog', { name: 'Remove this expense?' });
    await expect(removeDialog).toBeVisible();
    const removeHeading = removeDialog.getByRole('heading', {
      name: 'Remove this expense?',
    });
    await expect(removeHeading).toBeVisible();
    await expect(removeHeading).toBeFocused();
    const removeConfirm = removeDialog.getByRole('button', { name: 'Remove expense' });
    const removeCancel = removeDialog.getByRole('button', { name: 'Cancel' });
    const removeClose = removeDialog.getByRole('button', { name: 'Close dialog' });
    await expectInViewportAndHitTestable(page, removeConfirm);
    await expectInViewportAndHitTestable(page, removeCancel);

    // Forward Tab from the programmatically focused heading enters the dialog.
    await page.keyboard.press('Tab');
    await expect(removeClose).toBeFocused();
    await page.keyboard.press('Escape');
    await expect(removeDialog).toHaveCount(0);
    await expect(removeButton).toBeFocused();

    // Shift+Tab from the heading wraps to the last focusable instead of escaping.
    await removeButton.click();
    await expect(removeDialog).toBeVisible();
    await expect(removeHeading).toBeFocused();
    await page.keyboard.press('Shift+Tab');
    await expect(removeCancel).toBeFocused();
    await page.keyboard.press('Tab');
    await expect(removeClose).toBeFocused();
    await page.keyboard.press('Escape');
    await expect(removeDialog).toHaveCount(0);
    await expect(removeButton).toBeFocused();

    // Failed deletion stays inside the dialog, focuses the error, and still cancels cleanly.
    await page.route('**/api/v1/expenses/*', async (route) => {
      if (route.request().method() !== 'DELETE') {
        await route.continue();
        return;
      }
      await route.fulfill({
        status: 400,
        contentType: 'application/json',
        body: JSON.stringify({ detail: 'Delete failed' }),
      });
    });
    await removeButton.click();
    await expect(removeDialog).toBeVisible();
    await removeConfirm.click();
    await expect(removeDialog).toBeVisible();
    const removeError = removeDialog.getByRole('alert');
    await expect(removeError).toContainText('Delete failed');
    await expect(removeError).toBeFocused();
    await removeCancel.click();
    await expect(removeDialog).toHaveCount(0);
    await expect(removeButton).toBeFocused();

    await removeButton.click();
    await expect(removeDialog).toBeVisible();
    await removeConfirm.click();
    await expect(removeError).toContainText('Delete failed');
    await page.keyboard.press('Escape');
    await expect(removeDialog).toHaveCount(0);
    await expect(removeButton).toBeFocused();
    await page.unroute('**/api/v1/expenses/*');

    await removeButton.click();
    await expect(removeDialog).toBeVisible();
    await removeConfirm.click();
    await expect(removeDialog).toHaveCount(0);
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
  await expect(loanRow.getByRole('link', { name: new RegExp(loanName) })).toHaveAttribute(
    'href',
    `/loans/${loan.id}`,
  );
  await expect(loanRow.getByRole('link', { name: 'View loan' })).toHaveCount(0);
  await expect(loanRow).not.toContainText(/Paid on /);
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
  await expect(page.locator('.exp-head-add')).toBeVisible();
  await expect(page.locator('.exp-day-add')).toHaveCount(0);
  await expect(page.locator('.exp-fab')).toBeHidden();
  await expect(page.getByRole('button', { name: /^Add expense$/ })).toHaveCount(1);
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

  const addButton = page.locator('.exp-head-add');
  await expect(addButton).toBeVisible();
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
  await expect(page.locator('.exp-head-add')).toBeVisible();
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
  await expect(page.locator('.exp-head-add')).toBeHidden();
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


test('mobile calendar day totals stay compact and unclipped in month and week views', async ({
  page,
}) => {
  await page.setViewportSize({ width: 390, height: 844 });
  const today = await browserToday(page);
  const targetMonth = shiftMonthKeyValue(today.slice(0, 7), 2);
  const [firstDate, secondDate, thirdDate] = firstWeekDates(targetMonth);
  const amounts = [3_750_000, 5_450_000, 12_500_000];
  const expectedLabels = ['37.5k', '54.5k', '1.3L'];
  const dates = [firstDate, secondDate, thirdDate];
  for (const [index, date] of dates.entries()) {
    await seedExpense(page, {
      on: date,
      label: `Compact total ${index} ${uniqueSuffix()}`,
      amountPaise: amounts[index],
    });
  }

  await page.goto('/expenses');
  await page.getByRole('button', { name: 'Next month' }).click();
  await page.getByRole('button', { name: 'Next month' }).click();
  await expect(page.locator(`button[data-date="${firstDate}"]`)).toBeVisible();

  const assertCompactTotals = async (label: string) => {
    const metrics = await page
      .locator('.exp-calendar-grid .exp-calendar-day-total')
      .evaluateAll((elements) =>
        elements.map((element) => ({
          text: element.textContent ?? '',
          scrollWidth: element.scrollWidth,
          clientWidth: element.clientWidth,
          textOverflow: getComputedStyle(element).textOverflow,
        })),
      );
    expect(metrics.length, label).toBeGreaterThanOrEqual(3);
    for (const metric of metrics) {
      expect(metric.text, label).not.toContain('…');
      expect(metric.textOverflow, label).not.toBe('ellipsis');
      expect(metric.scrollWidth, label).toBeLessThanOrEqual(metric.clientWidth + 1);
    }
  };

  for (const [index, date] of dates.entries()) {
    const dayButton = page.locator(`button[data-date="${date}"]`);
    await expect(dayButton.locator('.exp-calendar-day-total')).toHaveText(
      expectedLabels[index],
    );
    expect(await dayButton.getAttribute('title')).toContain(formatInr(amounts[index]));
    expect(await dayButton.getAttribute('aria-label')).toContain(formatInr(amounts[index]));
  }
  await assertCompactTotals('month view');

  await page.locator(`button[data-date="${firstDate}"]`).click();
  await page
    .getByRole('group', { name: 'Calendar view' })
    .getByRole('button', { name: 'Week', exact: true })
    .click();
  await expect(page.locator('.exp-calendar-grid button[data-date]')).toHaveCount(7);
  for (const [index, date] of dates.entries()) {
    await expect(
      page.locator(`button[data-date="${date}"] .exp-calendar-day-total`),
    ).toHaveText(expectedLabels[index]);
  }
  await assertCompactTotals('week view');
  await assertNoHorizontalOverflow(page, 'mobile compact day totals');
});

test('mobile expense month arrows and category picker chevron meet touch target sizes', async ({
  page,
}) => {
  await page.setViewportSize({ width: 390, height: 844 });
  await page.goto('/expenses');
  await expect(page.getByRole('heading', { name: 'Spending calendar' })).toBeVisible();

  const previous = page.getByRole('button', { name: 'Previous month' });
  const next = page.getByRole('button', { name: 'Next month' });
  const previousBox = await previous.boundingBox();
  const nextBox = await next.boundingBox();
  expect(previousBox).toBeTruthy();
  expect(nextBox).toBeTruthy();
  expect(previousBox!.width).toBeGreaterThanOrEqual(40);
  expect(previousBox!.height).toBeGreaterThanOrEqual(40);
  expect(nextBox!.width).toBeGreaterThanOrEqual(40);
  expect(nextBox!.height).toBeGreaterThanOrEqual(40);
  expect(previousBox!.x + previousBox!.width).toBeLessThanOrEqual(nextBox!.x + 0.5);
  await expectInViewportAndHitTestable(page, previous);
  await expectInViewportAndHitTestable(page, next);

  await page.getByRole('button', { name: /^Add expense for / }).click();
  const dialog = page.getByRole('dialog', { name: 'Add expense' });
  await expect(dialog).toBeVisible();
  const toggle = dialog.locator('.exp-cat-picker-toggle');
  const input = dialog.locator('#exp-category');
  await expect(toggle).toBeVisible();
  const toggleBox = await toggle.boundingBox();
  const inputBox = await input.boundingBox();
  expect(toggleBox).toBeTruthy();
  expect(inputBox).toBeTruthy();
  expect(toggleBox!.width).toBeGreaterThanOrEqual(40);
  expect(toggleBox!.height).toBeGreaterThanOrEqual(40);
  await expectInViewportAndHitTestable(page, toggle);
  expect(toggleBox!.x).toBeGreaterThanOrEqual(inputBox!.x - 0.5);
  expect(toggleBox!.x + toggleBox!.width).toBeLessThanOrEqual(
    inputBox!.x + inputBox!.width + 0.5,
  );
  const inputPaddingRight = await input.evaluate((element) =>
    parseFloat(getComputedStyle(element).paddingRight),
  );
  expect(inputPaddingRight).toBeGreaterThanOrEqual(toggleBox!.width - 2);
});

for (const viewport of [
  { name: 'desktop', width: 1440, height: 1000 },
  { name: 'mobile', width: 390, height: 844 },
]) {
  test(`expense add and edit validation highlights fields and preserves values on ${viewport.name}`, async ({
    page,
  }) => {
    await page.setViewportSize({ width: viewport.width, height: viewport.height });
    const label = `Validation lunch ${viewport.name} ${uniqueSuffix()}`;
    await page.goto('/expenses');
    await expect(page.getByRole('heading', { name: 'Spending calendar' })).toBeVisible();
    const isMobile = viewport.width <= 768;
    await (isMobile ? page.locator('.exp-fab') : page.locator('.exp-head-add')).click();
    const dialog = page.getByRole('dialog', { name: 'Add expense' });
    await expect(dialog).toBeVisible();
    const submit = dialog.getByRole('button', { name: 'Add expense' });

    await submit.click();
    await expect(dialog.getByText('Fix the 2 highlighted fields before saving.')).toBeVisible();
    await expect(dialog.locator('#exp-date')).not.toHaveAttribute('aria-invalid', 'true');
    await expect(dialog.locator('#exp-label')).toHaveAttribute('aria-invalid', 'true');
    await expect(dialog.locator('#exp-label')).toHaveAttribute(
      'aria-describedby',
      'exp-label-error',
    );
    await expect(dialog.locator('#exp-amount')).toHaveAttribute('aria-invalid', 'true');
    await expect(dialog.locator('#exp-label-error')).toHaveText('Enter a label.');
    await expect(dialog.locator('#exp-amount-error')).toHaveText('Enter an amount.');
    await expect(dialog.locator('#exp-label')).toBeFocused();

    await dialog.locator('#exp-label').fill(label);
    await dialog.locator('#exp-amount').fill('0');
    await submit.click();
    await expect(dialog.getByText('Fix the highlighted field before saving.')).toBeVisible();
    await expect(dialog.locator('#exp-label')).not.toHaveAttribute('aria-invalid', 'true');
    await expect(dialog.locator('#exp-amount')).toHaveAttribute('aria-invalid', 'true');
    await expect(dialog.locator('#exp-amount-error')).toHaveText(
      'Enter an amount greater than 0.',
    );
    await expect(dialog.locator('#exp-amount')).toBeFocused();

    await dialog.locator('#exp-amount').fill('abc');
    await submit.click();
    await expect(dialog.locator('#exp-amount-error')).toHaveText('Enter a valid amount.');

    await dialog.locator('#exp-amount').fill('250');
    await dialog.locator('#exp-category').fill('Groceries');
    await dialog.getByRole('option', { name: /Groceries/ }).click();
    await expect(dialog.locator('#exp-category')).toHaveValue('Groceries (Needs)');

    await page.route('**/api/v1/expenses', async (route) => {
      if (route.request().method() !== 'POST') {
        await route.continue();
        return;
      }
      await route.fulfill({
        status: 400,
        contentType: 'application/json',
        body: JSON.stringify({ detail: 'Server rejected expense' }),
      });
    });
    await submit.click();
    await expect(dialog.getByText('Server rejected expense')).toBeVisible();
    await expect(dialog.locator('#exp-label')).toHaveValue(label);
    await expect(dialog.locator('#exp-amount')).toHaveValue('250');
    await expect(dialog.locator('#exp-category')).toHaveValue('Groceries (Needs)');
    await page.unroute('**/api/v1/expenses');

    await submit.click();
    await expect(dialog).toBeHidden();
    await expect(page.getByText('Expense added.')).toBeVisible();

    await page.getByRole('button', { name: `Edit ${label}` }).click();
    const editDialog = page.getByRole('dialog', { name: 'Edit expense' });
    await expect(editDialog).toBeVisible();
    await editDialog.locator('#exp-label').fill('');
    await editDialog.getByRole('button', { name: 'Save changes' }).click();
    await expect(
      editDialog.getByText('Fix the highlighted field before saving.'),
    ).toBeVisible();
    await expect(editDialog.locator('#exp-label')).toHaveAttribute('aria-invalid', 'true');
    await expect(editDialog.locator('#exp-label-error')).toHaveText('Enter a label.');
    await expect(editDialog.locator('#exp-label')).toBeFocused();
    await expect(editDialog.locator('#exp-amount')).toHaveValue('250');
    await page.keyboard.press('Escape');
    await expect(editDialog).toBeHidden();
    await assertNoHorizontalOverflow(page, `${viewport.name} expense validation`);
  });
}
