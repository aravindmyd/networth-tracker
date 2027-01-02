import {
  apiGetJson,
  assertTableHeaderLayout,
  E2E_NAME,
  expect,
  expectRowMenuActions,
  test,
  uniqueSuffix,
} from './support';

interface PaymentRow {
  amount_paise: number;
  is_prepayment: boolean;
}

test('create a loan, mark an EMI paid, record a prepayment and inspect the schedule', async ({
  page,
}) => {
  const loanName = `E2E Loan ${uniqueSuffix()}`;
  await page.goto('/loans');
  await expect(page.getByRole('heading', { name: 'Loans', exact: true })).toBeVisible();
  const listTitleY = (await page.locator('h1').boundingBox())?.y ?? 0;
  const addLoanButton = page.getByRole('button', { name: 'Add loan' }).first();
  await addLoanButton.click();
  const addDialog = page.getByRole('dialog', { name: 'Add loan' });
  await expect(addDialog).toBeVisible();
  await expect(
    addDialog.getByRole('heading', { name: 'Add loan', exact: true }),
  ).toBeFocused();
  await page.keyboard.press('Escape');
  await expect(addDialog).toBeHidden();
  await expect(page.locator('#loan-name')).toHaveCount(0);
  await expect(addLoanButton).toBeFocused();
  await addLoanButton.click();
  await expect(addDialog).toBeVisible();
  await expect(
    addDialog.getByRole('heading', { name: 'Add loan', exact: true }),
  ).toBeFocused();
  await expect(addDialog.locator('#loan-name')).toBeVisible();
  await expect(addDialog.locator('#loan-owner option', { hasText: E2E_NAME })).toHaveCount(1);
  await addDialog.locator('#loan-type').selectOption('personal');
  await addDialog.locator('#loan-name').fill(loanName);
  await addDialog.locator('#loan-lender').fill('E2E Bank');
  await addDialog.locator('#loan-owner').selectOption(E2E_NAME);
  await addDialog.locator('#loan-principal').fill('120000');
  await addDialog.locator('#loan-rate').fill('12');
  await addDialog.locator('#loan-tenure').fill('12');
  await addDialog.getByRole('button', { name: 'Add loan' }).click();
  await expect(addDialog).toBeHidden();

  await expect(page.locator('.notice')).toContainText(`${loanName} added.`);
  await assertTableHeaderLayout(page, '.loans-table', 'Loans table', {
    numericHeaders: ['Outstanding', 'EMI', 'Due date', 'Last payment / closed'],
  });
  await expectRowMenuActions(
    page,
    page
      .locator('.loans-table tbody tr', { hasText: loanName })
      .getByRole('button', { name: `Actions for ${loanName}` }),
    ['View details', 'View payment history'],
    'Loans desktop row menu',
  );
  const loanSearch = page.getByRole('searchbox', { name: 'Search loans' });
  await loanSearch.fill('no-such-loan-xyz');
  await expect(page.getByText('No loans match your search')).toBeVisible();
  await page.getByRole('button', { name: 'Clear filters' }).click();
  await expect(loanSearch).toHaveValue('');
  await expect(page.getByRole('link', { name: loanName, exact: true })).toBeVisible();

  await page.setViewportSize({ width: 390, height: 844 });
  const mobileLoanCard = page.locator('.loans-mobile-list .mobile-card', { hasText: loanName });
  await expect(mobileLoanCard).toBeVisible();
  await expectRowMenuActions(
    page,
    mobileLoanCard.getByRole('button', { name: `Actions for ${loanName}` }),
    ['View details', 'View payment history'],
    'Loans mobile card menu',
  );
  await page.setViewportSize({ width: 1440, height: 1000 });

  await page.getByRole('link', { name: loanName, exact: true }).click();
  await expect(page).toHaveURL(/\/loans\/\d+$/);
  await expect(page.getByRole('heading', { name: loanName, exact: true })).toBeVisible();
  const detailTitleY = (await page.locator('h1').boundingBox())?.y ?? 0;
  expect(Math.abs(detailTitleY - listTitleY)).toBeLessThanOrEqual(1);
  await expect(page.locator('.detail-big')).toBeVisible();
  await expect(page.locator('.detail-card')).toHaveCount(0);
  const loanTabs = page.getByRole('tablist', { name: 'Loan sections' });
  await expect(loanTabs.getByRole('tab')).toHaveCount(4);
  const overviewTab = loanTabs.getByRole('tab', { name: 'Overview' });
  const scheduleTab = loanTabs.getByRole('tab', { name: 'Schedule' });
  const paymentsTab = loanTabs.getByRole('tab', { name: 'Payments' });
  const documentsTab = loanTabs.getByRole('tab', { name: 'Documents' });
  await expect(overviewTab).toHaveAttribute('aria-selected', 'true');
  await expect(page.getByRole('tabpanel', { name: 'Overview' })).toBeVisible();

  // Edit and delete live in More actions, not as separate header buttons.
  const pageheadActions = page.locator('.pagehead-actions');
  await expect(pageheadActions.getByRole('button', { name: 'Edit loan' })).toHaveCount(0);
  await expect(pageheadActions.getByRole('button', { name: 'Delete loan' })).toHaveCount(0);
  await expect(pageheadActions.getByRole('button', { name: 'Record payment' })).toBeVisible();
  const moreActionsButton = page.getByRole('button', { name: 'More actions' });
  await moreActionsButton.click();
  const moreItems = page.getByRole('menuitem');
  await expect(moreItems.last()).toHaveText('Delete loan');
  await expect(moreItems.last()).toHaveClass(/is-danger/);
  await page.getByRole('menuitem', { name: 'Delete loan' }).click();
  await expect(
    page.getByRole('heading', { name: `Delete ${loanName} permanently?` }),
  ).toBeFocused();
  await page.keyboard.press('Escape');
  await expect(
    page.getByRole('heading', { name: `Delete ${loanName} permanently?` }),
  ).toHaveCount(0);
  await expect(moreActionsButton).toBeFocused();
  await moreActionsButton.click();
  await page.getByRole('menuitem', { name: 'Edit loan' }).click();
  await expect(page).toHaveURL(/#edit$/);
  let editDialog = page.getByRole('dialog', { name: 'Edit loan' });
  await expect(editDialog).toBeVisible();
  await expect(editDialog.getByRole('heading', { name: 'Loan identity' })).toBeVisible();
  await expect(editDialog.getByRole('heading', { name: 'Loan terms' })).toBeVisible();
  await expect(editDialog.getByRole('button', { name: 'Close edit' })).toHaveCount(0);
  await editDialog.locator('#edit-loan-lender').fill('E2E Bank Updated');
  await editDialog.getByRole('button', { name: 'Save changes' }).click();
  await expect(editDialog).toBeHidden();
  await expect(page).toHaveURL(/\/loans\/\d+$/);
  await expect(page.locator('.notice')).toContainText(`${loanName} updated.`);
  await expect(page.getByText('E2E Bank Updated', { exact: true })).toBeVisible();

  const loanId = Number(new URL(page.url()).pathname.split('/').pop());

  // Old hash routes open the matching tab.
  await page.goto(`/loans/${loanId}#schedule`);
  await expect(scheduleTab).toHaveAttribute('aria-selected', 'true');
  await expect(page.getByRole('tabpanel', { name: 'Schedule' })).toBeVisible();
  await page.goto(`/loans/${loanId}#payments`);
  await expect(paymentsTab).toHaveAttribute('aria-selected', 'true');
  await expect(page.getByRole('heading', { name: 'Payments', exact: true })).toBeVisible();
  await page.goto(`/loans/${loanId}#documents`);
  await expect(documentsTab).toHaveAttribute('aria-selected', 'true');
  await expect(
    page.getByRole('heading', { name: 'Documents', exact: true, level: 2 }),
  ).toBeVisible();
  await page.goto(`/loans/${loanId}#details`);
  await expect(overviewTab).toHaveAttribute('aria-selected', 'true');
  await expect(page.getByRole('heading', { name: 'Loan details', exact: true })).toBeVisible();
  await page.goto(`/loans/${loanId}#record-payment`);
  await expect(paymentsTab).toHaveAttribute('aria-selected', 'true');
  await expect(page.getByRole('heading', { name: 'Record payment' })).toBeVisible();
  await page.goto(`/loans/${loanId}`);
  await expect(overviewTab).toHaveAttribute('aria-selected', 'true');

  // ArrowRight moves between tabs and keeps the panel labelled by the active tab.
  await overviewTab.focus();
  await page.keyboard.press('ArrowRight');
  await expect(scheduleTab).toHaveAttribute('aria-selected', 'true');
  await expect(scheduleTab).toBeFocused();
  const schedulePanel = page.getByRole('tabpanel', { name: 'Schedule' });
  await expect(schedulePanel).toBeVisible();
  await expect(schedulePanel).toHaveAttribute(
    'aria-labelledby',
    (await scheduleTab.getAttribute('id')) ?? '',
  );
  await page.keyboard.press('End');
  await expect(documentsTab).toHaveAttribute('aria-selected', 'true');
  await expect(documentsTab).toBeFocused();
  await page.keyboard.press('Home');
  await expect(overviewTab).toHaveAttribute('aria-selected', 'true');
  await expect(overviewTab).toBeFocused();
  await page.keyboard.press('ArrowLeft');
  await expect(documentsTab).toHaveAttribute('aria-selected', 'true');

  await scheduleTab.click();
  await expect(page).toHaveURL(/#schedule$/);
  await expect(page.getByRole('tabpanel', { name: 'Schedule' })).toBeVisible();
  const schedule = page.getByRole('region', { name: 'Payment schedule' });
  await expect(schedule).toBeVisible();
  await expect(schedule.locator('tbody tr')).toHaveCount(12);

  // Recording a payment takes one click from the loan page.
  let paymentClicks = 0;
  await page.locator('.pagehead-actions').getByRole('button', { name: 'Record payment' }).click();
  paymentClicks += 1;
  await expect(page).toHaveURL(/#record-payment$/);
  await expect(page.getByRole('heading', { name: 'Record payment' })).toBeVisible();
  expect(paymentClicks).toBeLessThanOrEqual(2);
  const paymentTypes = page.getByRole('group', { name: 'Payment type' });
  await expect(paymentTypes.getByRole('button')).toHaveCount(2);
  await expect(paymentTypes.getByRole('button', { name: /^Scheduled EMI / })).toHaveAttribute(
    'aria-pressed',
    'true',
  );
  await expect(paymentTypes.getByRole('button', { name: 'Dated payment' })).toHaveCount(0);
  await expect(paymentTypes.getByRole('button', { name: 'Partial / custom' })).toHaveCount(0);
  const browserToday = await page.evaluate(() => {
    const now = new Date();
    const y = now.getFullYear();
    const m = String(now.getMonth() + 1).padStart(2, '0');
    const d = String(now.getDate()).padStart(2, '0');
    return `${y}-${m}-${d}`;
  });
  await expect(page.locator('#pay-emi-date')).toBeVisible();
  await expect(page.locator('#pay-emi-date')).toHaveValue(browserToday);
  await paymentTypes.getByRole('button', { name: 'Custom payment' }).click();
  await expect(page.locator('#pay-amount')).toBeVisible();
  await expect(page.locator('#pay-date')).toBeVisible();
  await expect(page.locator('#pay-date')).toHaveValue(browserToday);
  await expect(page.locator('#pay-principal')).not.toBeVisible();
  await page.getByText('Customize principal / interest split').click();
  await expect(page.locator('#pay-principal')).toBeVisible();
  await expect(page.locator('#pay-interest')).toBeVisible();
  await paymentTypes.getByRole('button', { name: /^Scheduled EMI / }).click();
  await page.getByRole('button', { name: 'Confirm EMI paid' }).click();
  await expect(page.locator('.notice').filter({ hasText: /EMI #1/ })).toContainText(
    'marked paid.',
  );
  await scheduleTab.click();
  await expect(schedule).toBeVisible();
  await expect(schedule.locator('tbody tr')).toHaveCount(11);

  await overviewTab.click();
  await expect(page).toHaveURL(/\/loans\/\d+$/);
  await page.getByRole('button', { name: 'More actions' }).click();
  await page.getByRole('menuitem', { name: 'Prepayment' }).click();
  await expect(page).toHaveURL(/#prepayment$/);
  const prepaymentDialog = page.getByRole('dialog', { name: 'Prepayment' });
  await expect(prepaymentDialog).toBeVisible();
  await prepaymentDialog.locator('#prepay-amount').fill('10000');
  await prepaymentDialog.getByRole('button', { name: 'Record prepayment' }).click();
  await expect(
    page.locator('.notice').filter({ hasText: 'Prepayment of ₹10,000 recorded.' }),
  ).toBeVisible();
  await prepaymentDialog.getByRole('button', { name: 'Close dialog' }).click();
  await expect(prepaymentDialog).toBeHidden();
  await expect(page).toHaveURL(/\/loans\/\d+$/);

  await paymentsTab.click();
  await expect(page).toHaveURL(/#payments$/);
  await expect(page.getByRole('heading', { name: 'Payments', exact: true })).toBeVisible();
  await expect(page.getByRole('heading', { name: 'Record payment' })).toBeVisible();
  await expect(
    page
      .locator('#payments')
      .getByText('Prepayment', { exact: true })
      .first(),
  ).toBeVisible();

  // After a payment, loan terms are locked and the edit form explains why up front.
  await overviewTab.click();
  await page.getByRole('button', { name: 'More actions' }).click();
  await page.getByRole('menuitem', { name: 'Edit loan' }).click();
  editDialog = page.getByRole('dialog', { name: 'Edit loan' });
  await expect(editDialog).toBeVisible();
  await expect(editDialog.getByRole('heading', { name: 'Loan identity' })).toBeVisible();
  await expect(editDialog.getByRole('heading', { name: 'Loan terms' })).toHaveCount(0);
  await expect(editDialog.locator('.edit-note')).toContainText('are locked');
  await expect(editDialog.locator('.edit-note')).toContainText('close and re-add the loan');
  await expect(editDialog.locator('#edit-loan-lender')).toBeVisible();
  await expect(editDialog.locator('#edit-loan-principal')).toHaveCount(0);
  await editDialog.getByRole('button', { name: 'Cancel' }).click();
  await expect(editDialog).toBeHidden();
  await expect(page).toHaveURL(/\/loans\/\d+$/);

  // Delete is only reachable from More actions with danger styling, and keeps its confirmation.
  await expect(pageheadActions.getByRole('button', { name: 'Delete loan' })).toHaveCount(0);
  await page.getByRole('button', { name: 'More actions' }).click();
  const deleteItem = page.getByRole('menuitem', { name: 'Delete loan' });
  await expect(deleteItem).toHaveClass(/is-danger/);
  await deleteItem.click();
  await expect(page.getByRole('heading', { name: `Delete ${loanName} permanently?` })).toBeVisible();
  await page.getByRole('button', { name: 'Cancel' }).click();
  await expect(page.getByRole('heading', { name: `Delete ${loanName} permanently?` })).toHaveCount(0);

  const payments = await apiGetJson<PaymentRow[]>(page, `/api/v1/loans/${loanId}/payments`);
  expect(payments).toHaveLength(2);
  expect(payments.some((payment) => payment.is_prepayment && payment.amount_paise === 1_000_000)).toBe(
    true,
  );
});

test('unified Record payment modal supports Scheduled EMI and Custom payment with date and P/I split', async ({
  page,
}) => {
  const loanName = `E2E Unified Loan ${uniqueSuffix()}`;
  await page.goto('/loans');
  await page.getByRole('button', { name: 'Add loan' }).first().click();
  const addDialog = page.getByRole('dialog', { name: 'Add loan' });
  await addDialog.locator('#loan-type').selectOption('personal');
  await addDialog.locator('#loan-name').fill(loanName);
  await addDialog.locator('#loan-principal').fill('100000');
  await addDialog.locator('#loan-rate').fill('12');
  await addDialog.locator('#loan-tenure').fill('12');
  await addDialog.getByRole('button', { name: 'Add loan' }).click();
  await expect(addDialog).toBeHidden();

  const row = page.locator('.loans-table tbody tr', { hasText: loanName });
  await expect(row).toBeVisible();
  await row.getByRole('button', { name: `Record payment for ${loanName}` }).click();

  const dialog = page.getByRole('dialog', { name: 'Record payment' });
  await expect(dialog).toBeVisible();
  await expect(dialog.getByText(new RegExp(`${loanName} · Outstanding`))).toBeVisible();

  const paymentTypes = dialog.getByRole('group', { name: 'Payment type' });
  await expect(paymentTypes.getByRole('button')).toHaveCount(2);
  await expect(paymentTypes.getByRole('button', { name: /^Scheduled EMI / })).toHaveAttribute(
    'aria-pressed',
    'true',
  );
  await expect(paymentTypes.getByRole('button', { name: 'Dated payment' })).toHaveCount(0);

  const browserToday = await page.evaluate(() => {
    const now = new Date();
    const y = now.getFullYear();
    const m = String(now.getMonth() + 1).padStart(2, '0');
    const d = String(now.getDate()).padStart(2, '0');
    return `${y}-${m}-${d}`;
  });
  await expect(dialog.locator('#dialog-payment-emi-date')).toHaveValue(browserToday);

  await paymentTypes.getByRole('button', { name: 'Custom payment' }).click();
  await expect(dialog.locator('#dialog-payment-amount')).toBeVisible();
  await expect(dialog.locator('#dialog-payment-date')).toHaveValue(browserToday);
  await expect(dialog.locator('#dialog-payment-principal')).not.toBeVisible();

  await dialog.locator('#dialog-payment-amount').fill('10000');
  await dialog.locator('#dialog-payment-mode').selectOption('UPI');
  await dialog.locator('#dialog-payment-note').fill('Part payment test');
  await dialog.getByText('Customize principal / interest split').click();
  await dialog.locator('#dialog-payment-principal').fill('9000');
  await dialog.locator('#dialog-payment-interest').fill('1000');
  await dialog.getByRole('button', { name: 'Record payment' }).click();

  await expect(dialog).toBeHidden();
  await expect(page.locator('.notice')).toContainText(
    `Payment of ₹10,000 recorded for ${loanName}`,
  );
});

test('loans table displays due dates with urgency styling, sortable headers, and mobile sort control', async ({
  page,
}) => {
  const suffix = uniqueSuffix();
  const overdueName = `AAA Overdue ${suffix}`;
  const soonName = `BBB Soon ${suffix}`;
  const noDueName = `CCC NoDue ${suffix}`;

  const addDaysIso = (days: number) => {
    const parts = new Intl.DateTimeFormat('en-GB', {
      timeZone: 'Asia/Kolkata',
      year: 'numeric',
      month: '2-digit',
      day: '2-digit',
    }).formatToParts(new Date());
    const get = (type: string) => Number(parts.find((p) => p.type === type)?.value ?? '0');
    const d = new Date(Date.UTC(get('year'), get('month') - 1, get('day') + days));
    return d.toISOString().slice(0, 10);
  };

  await page.route('**/api/v1/loans?*', async (route) => {
    await route.fulfill({
      status: 200,
      contentType: 'application/json',
      body: JSON.stringify([
        {
          id: 901,
          type: 'personal',
          name: overdueName,
          lender: 'Alpha Bank',
          owner: E2E_NAME,
          principal_paise: 100_000_00,
          annual_rate_pct: 12,
          tenure_months: 12,
          emi_paise: 9_000_00,
          first_due_on: addDaysIso(-3),
          start_on: null,
          maturity_on: null,
          opening_paid_instalments: 0,
          outstanding_principal_paise: 80_000_00,
          remaining_total_paise: 85_000_00,
          status: 'active',
          closed_on: null,
          last_payment_on: addDaysIso(-33),
          next_due_on: addDaysIso(-3),
          has_legacy_prepayment: false,
          closure_type: null,
          collateral: {},
        },
        {
          id: 902,
          type: 'gold',
          name: soonName,
          lender: 'Zeta Gold',
          owner: E2E_NAME,
          principal_paise: 200_000_00,
          annual_rate_pct: 10,
          tenure_months: 0,
          emi_paise: 0,
          first_due_on: null,
          start_on: addDaysIso(-300),
          maturity_on: addDaysIso(3),
          opening_paid_instalments: 0,
          outstanding_principal_paise: 200_000_00,
          remaining_total_paise: 205_000_00,
          status: 'active',
          closed_on: null,
          last_payment_on: null,
          next_due_on: addDaysIso(3),
          has_legacy_prepayment: false,
          closure_type: null,
          collateral: {},
        },
        {
          id: 903,
          type: 'shop',
          name: noDueName,
          lender: 'Mid Bank',
          owner: E2E_NAME,
          principal_paise: 50_000_00,
          annual_rate_pct: 0,
          tenure_months: 0,
          emi_paise: 0,
          first_due_on: null,
          start_on: null,
          maturity_on: null,
          opening_paid_instalments: 0,
          outstanding_principal_paise: 25_000_00,
          remaining_total_paise: 25_000_00,
          status: 'active',
          closed_on: null,
          last_payment_on: null,
          next_due_on: null,
          has_legacy_prepayment: false,
          closure_type: null,
          collateral: {},
        },
      ]),
    });
  });

  await page.goto('/loans');
  const table = page.locator('.loans-table');
  await expect(table).toBeVisible();

  const rowNames = () => table.locator('tbody tr .table-primary-link').allTextContents();

  // Default sort: Loan ascending.
  await expect(table.locator('th', { hasText: /^Loan/ })).toHaveAttribute('aria-sort', 'ascending');
  expect(await rowNames()).toEqual([overdueName, soonName, noDueName]);

  // Urgency styling renders for overdue and due-soon rows.
  await expect(
    table.locator('tbody tr', { hasText: overdueName }).locator('.due-overdue').first(),
  ).toBeVisible();
  await expect(table.locator('tbody tr', { hasText: overdueName })).toContainText('Overdue');
  await expect(
    table.locator('tbody tr', { hasText: soonName }).locator('.due-soon').first(),
  ).toBeVisible();
  await expect(table.locator('tbody tr', { hasText: soonName })).toContainText('In 3d');

  // Sort by Due date ascending: overdue, soon, then null last.
  const dueHeader = table.locator('th', { hasText: 'Due date' });
  await dueHeader.getByRole('button', { name: 'Due date' }).click();
  await expect(dueHeader).toHaveAttribute('aria-sort', 'ascending');
  expect(await rowNames()).toEqual([overdueName, soonName, noDueName]);

  // Toggle Due date descending: soon, overdue, then null STILL last.
  await dueHeader.getByRole('button', { name: 'Due date' }).click();
  await expect(dueHeader).toHaveAttribute('aria-sort', 'descending');
  expect(await rowNames()).toEqual([soonName, overdueName, noDueName]);

  // Sort by Outstanding descending.
  const outstandingHeader = table.locator('th', { hasText: 'Outstanding' });
  await outstandingHeader.getByRole('button', { name: 'Outstanding' }).click();
  await expect(outstandingHeader).toHaveAttribute('aria-sort', 'descending');
  expect(await rowNames()).toEqual([soonName, overdueName, noDueName]);

  // Sort by Loan descending via active toggle.
  const loanHeader = table.locator('th', { hasText: /^Loan/ });
  await loanHeader.getByRole('button', { name: 'Loan' }).click();
  await expect(loanHeader).toHaveAttribute('aria-sort', 'ascending');
  await loanHeader.getByRole('button', { name: 'Loan' }).click();
  await expect(loanHeader).toHaveAttribute('aria-sort', 'descending');
  expect(await rowNames()).toEqual([noDueName, soonName, overdueName]);

  // Mobile sort control and zero horizontal overflow at 390x844.
  await page.setViewportSize({ width: 390, height: 844 });
  const mobileSortSelect = page.getByLabel('Sort loans by');
  await expect(mobileSortSelect).toBeVisible();
  await mobileSortSelect.selectOption('due');
  const mobileTitles = () =>
    page.locator('.loans-mobile-list .mobile-card-title').allTextContents();
  expect(await mobileTitles()).toEqual([overdueName, soonName, noDueName]);
  await expect(
    page.locator('.loans-mobile-list .mobile-card', { hasText: overdueName }),
  ).toContainText('Overdue');
  await expect(
    page.locator('.loans-mobile-list .mobile-card', { hasText: soonName }),
  ).toContainText('In 3d');

  const overflow = await page.evaluate(
    () => document.documentElement.scrollWidth - window.innerWidth,
  );
  expect(overflow).toBeLessThanOrEqual(0);
});

test('loans summary card shows green MoM debt reduction when prior snapshot exists', async ({
  page,
}) => {
  await page.route('**/api/v1/loans?status=all*', async (route) => {
    await route.fulfill({
      status: 200,
      contentType: 'application/json',
      body: JSON.stringify([
        {
          id: 9101,
          household_id: 1,
          name: 'MoM Home Loan',
          lender: 'E2E Bank',
          type: 'home',
          owner: E2E_NAME,
          principal_paise: 10_000_000,
          outstanding_principal_paise: 4_550_000,
          remaining_total_paise: 4_550_000,
          annual_rate_pct: '8.5',
          tenure_months: 120,
          emi_paise: 125_000,
          emi_due_day: 5,
          disbursed_on: '2024-01-01',
          first_emi_on: '2024-02-05',
          next_due_on: null,
          last_payment_on: null,
          closed_on: null,
          status: 'active',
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
          id: 801,
          month: '2026-12',
          source: 'auto',
          assets_paise: 20_000_000,
          liabilities_paise: 5_000_000,
          net_worth_paise: 15_000_000,
          invested_paise: 18_000_000,
          note: null,
          locked: true,
        },
      ]),
    });
  });

  await page.goto('/loans');
  const remainingCard = page.locator('.summary-cards > .stat-card').first();
  await expect(remainingCard).toContainText('↓ ₹4,500 (9.0%) vs Dec');
  await expect(remainingCard.locator('.stat-card-hint')).toHaveClass(/is-positive/);

  // Zero horizontal overflow on desktop and mobile.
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

test('loans summary card shows MoM hint when filtered by loan type', async ({ page }) => {
  await page.route('**/api/v1/loans?status=all*', async (route) => {
    await route.fulfill({
      status: 200,
      contentType: 'application/json',
      body: JSON.stringify([
        {
          id: 9102,
          household_id: 1,
          name: 'MoM Personal Loan',
          lender: 'E2E Bank',
          type: 'personal',
          owner: E2E_NAME,
          principal_paise: 5_000_000,
          outstanding_principal_paise: 1_800_000,
          remaining_total_paise: 1_800_000,
          annual_rate_pct: '11.5',
          tenure_months: 60,
          emi_paise: 55_000,
          emi_due_day: 10,
          disbursed_on: '2025-01-01',
          first_emi_on: '2025-02-10',
          next_due_on: null,
          last_payment_on: null,
          closed_on: null,
          status: 'active',
          note: null,
        },
        {
          id: 9103,
          household_id: 1,
          name: 'MoM Gold Loan',
          lender: 'E2E Gold Bank',
          type: 'gold',
          owner: E2E_NAME,
          principal_paise: 3_000_000,
          outstanding_principal_paise: 2_500_000,
          remaining_total_paise: 2_500_000,
          annual_rate_pct: '9.0',
          tenure_months: 12,
          emi_paise: 0,
          emi_due_day: 15,
          disbursed_on: '2025-06-01',
          first_emi_on: '2025-07-15',
          next_due_on: null,
          last_payment_on: null,
          closed_on: null,
          status: 'active',
          note: null,
        },
      ]),
    });
  });

  const requestedLoanTypes: Array<string | null> = [];
  await page.route('**/api/v1/history*', async (route) => {
    const url = new URL(route.request().url());
    const loanType = url.searchParams.get('loan_type');
    requestedLoanTypes.push(loanType);
    const liab = loanType === 'personal' ? 2_000_000 : 5_000_000;
    await route.fulfill({
      status: 200,
      contentType: 'application/json',
      body: JSON.stringify([
        {
          id: 803,
          month: '2026-12',
          source: 'auto',
          assets_paise: 0,
          liabilities_paise: liab,
          net_worth_paise: -liab,
          invested_paise: 0,
          note: null,
          locked: true,
        },
      ]),
    });
  });

  await page.goto('/loans?type=personal');
  const remainingCard = page.locator('.summary-cards > .stat-card').first();
  // 1,800,000 vs 2,000,000 = -₹2,000 (10.0%)
  await expect(remainingCard).toContainText('↓ ₹2,000 (10.0%) vs Dec');
  await expect(remainingCard.locator('.stat-card-hint')).toHaveClass(/is-positive/);
  expect(requestedLoanTypes).toContain('personal');
});

test('prepayment simulator updates interest saved, months cut and resets cleanly', async ({
  page,
}) => {
  const loanName = `E2E Sim Loan ${uniqueSuffix()}`;
  await page.goto('/loans');
  await page.getByRole('button', { name: 'Add loan' }).first().click();
  const addDialog = page.getByRole('dialog', { name: 'Add loan' });
  await addDialog.locator('#loan-type').selectOption('personal');
  await addDialog.locator('#loan-name').fill(loanName);
  await addDialog.locator('#loan-owner').selectOption(E2E_NAME);
  await addDialog.locator('#loan-principal').fill('500000');
  await addDialog.locator('#loan-rate').fill('12');
  await addDialog.locator('#loan-tenure').fill('36');
  await addDialog.getByRole('button', { name: 'Add loan' }).click();
  await expect(addDialog).toBeHidden();

  await page.getByRole('link', { name: loanName, exact: true }).click();
  const sim = page.locator('#prepayment-simulator');
  await expect(sim).toBeVisible();
  await expect(sim.getByRole('heading', { name: 'Prepayment simulator' })).toBeVisible();
  await expect(sim.getByRole('button', { name: 'Reset' })).toBeDisabled();

  await sim.locator('#sim-lump-sum').fill('50000');
  await sim.locator('#sim-extra-emi').fill('2000');
  await expect(sim).not.toContainText('0 months');
  await expect(sim.getByRole('button', { name: 'Reset' })).toBeEnabled();

  await page.setViewportSize({ width: 390, height: 844 });
  const overflow = await page.evaluate(
    () => document.documentElement.scrollWidth - window.innerWidth,
  );
  expect(overflow).toBeLessThanOrEqual(0);

  await sim.getByRole('button', { name: 'Reset' }).click();
  await expect(sim.locator('#sim-lump-sum')).toHaveValue('');
  await expect(sim.locator('#sim-extra-emi')).toHaveValue('');
  await expect(sim.getByRole('button', { name: 'Reset' })).toBeDisabled();
});
