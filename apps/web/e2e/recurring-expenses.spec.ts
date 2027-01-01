import {
  apiGetJson,
  assertNoHorizontalOverflow,
  expect,
  test,
  uniqueSuffix,
} from './support';

interface RecurringRow {
  id: number;
  label: string;
  amount_paise: number;
  next_due_date: string;
  active: boolean;
  last_logged_on: string | null;
}

interface ExpensePage {
  items: {
    id: number;
    label: string;
    amount_paise: number;
    on: string;
  }[];
}

for (const viewport of [
  { name: 'desktop', width: 1440, height: 1000 },
  { name: 'mobile', width: 390, height: 844 },
]) {
  test(`creates, logs, pauses, resumes, and deletes a recurring bill on ${viewport.name}`, async ({
    page,
  }) => {
    await page.setViewportSize({ width: viewport.width, height: viewport.height });
    const suffix = uniqueSuffix();
    const label = `FiberBill-${viewport.name}-${suffix}`;

    await page.goto('/expenses');
    await page
      .getByRole('group', { name: 'Expense sections' })
      .getByRole('button', { name: 'Recurring' })
      .click();
    await expect(page.getByRole('heading', { name: 'Recurring bills' })).toBeVisible();
    await expect(page.getByRole('button', { name: 'Add expense' })).toHaveCount(0);
    await expect(page.getByRole('button', { name: 'Add recurring' }).first()).toBeVisible();
    await assertNoHorizontalOverflow(page, `recurring tab (${viewport.name})`);

    // Create recurring bill due Jan 31 with day_of_month=31 to verify month-end clamping
    await page.getByRole('button', { name: 'Add recurring' }).first().click();
    const dialog = page.getByRole('dialog', { name: 'Add recurring bill' });
    await expect(dialog).toBeVisible();

    await dialog.getByLabel('Label').fill(label);
    await dialog.getByLabel('Amount (INR)').fill('999');
    await dialog.getByLabel('Cadence').selectOption('monthly');
    await dialog.getByLabel('Day of month (1-31)').fill('31');
    await dialog.getByLabel('Next due date').fill('2026-01-31');
    await dialog.getByRole('button', { name: 'Save recurring bill' }).click();

    await expect(dialog).toBeHidden();
    const row =
      viewport.name === 'desktop'
        ? page.getByRole('row').filter({ hasText: label })
        : page.getByRole('listitem').filter({ hasText: label });
    await expect(row).toBeVisible();
    await expect(row).toContainText('Active');
    await expect(row).toContainText('Monthly');
    await expect(row).toContainText('31 Jan 2026');
    await expect(page.getByText('Active bills', { exact: true })).toBeVisible();
    await expect(page.getByText('Due soon / overdue', { exact: true })).toBeVisible();
    await expect(page.getByText('Monthly equivalent', { exact: true })).toBeVisible();
    if (viewport.name === 'desktop') {
      const nextDueHeader = page.locator('.rec-table thead th').filter({ hasText: 'Next due' });
      await expect(nextDueHeader).toHaveAttribute('aria-sort', 'ascending');
      await nextDueHeader.getByRole('button', { name: 'Next due' }).click();
      await expect(nextDueHeader).toHaveAttribute('aria-sort', 'descending');
    } else {
      await expect(page.getByRole('combobox', { name: 'Sort recurring bills' })).toBeVisible();
    }
    await assertNoHorizontalOverflow(page, `recurring row (${viewport.name})`);

    // Log expense -> creates real expense and advances next_due_date to 28 Feb 2026
    await row.getByRole('button', { name: 'Log expense' }).click();
    await expect(page.getByText(/Logged .* Next due 28 Feb 2026/)).toBeVisible();
    await expect(row).toContainText('28 Feb 2026');

    const recurringAfterLog = await apiGetJson<RecurringRow[]>(
      page,
      '/api/v1/recurring-expenses',
    );
    const createdItem = recurringAfterLog.find((r) => r.label === label);
    expect(createdItem).toBeTruthy();
    expect(createdItem?.next_due_date).toBe('2026-02-28');
    expect(createdItem?.last_logged_on).toBe('2026-01-31');

    const expenses = await apiGetJson<ExpensePage>(
      page,
      `/api/v1/expenses?q=${encodeURIComponent(label)}`,
    );
    expect(expenses.items.some((e) => e.label === label && e.on === '2026-01-31')).toBeTruthy();

    // Pause -> Resume via ActionMenu
    await row.getByRole('button', { name: `Actions for ${label}` }).click();
    await page.getByRole('menuitem', { name: 'Pause' }).click();
    await expect(row).toContainText('Paused');
    await row.getByRole('button', { name: `Actions for ${label}` }).click();
    await page.getByRole('menuitem', { name: 'Resume' }).click();
    await expect(row).toContainText('Active');

    // Delete permanently via ActionMenu + ConfirmPanel
    await row.getByRole('button', { name: `Actions for ${label}` }).click();
    await page.getByRole('menuitem', { name: 'Delete' }).click();
    const confirm = page.getByRole('group', { name: `Delete ${label} permanently?` });
    await expect(confirm).toBeVisible();
    await confirm.getByRole('button', { name: 'Delete recurring bill permanently' }).click();
    await expect(row).toHaveCount(0);
    await assertNoHorizontalOverflow(page, `recurring after delete (${viewport.name})`);
  });
}
