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
  await expect(page.getByRole('heading', { name: 'Loans' })).toBeVisible();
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
    numericHeaders: ['Outstanding', 'EMI', 'Last payment / closed'],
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
  await expect(page.locator('.detail-big')).toBeVisible();
  await expect(page.locator('.detail-card')).toHaveCount(7);

  const deleteLoanButton = page.getByRole('button', { name: 'Delete loan' });
  await deleteLoanButton.click();
  await expect(
    page.getByRole('heading', { name: `Delete ${loanName} permanently?` }),
  ).toBeFocused();
  await page.keyboard.press('Escape');
  await expect(
    page.getByRole('heading', { name: `Delete ${loanName} permanently?` }),
  ).toHaveCount(0);
  await expect(deleteLoanButton).toBeFocused();

  // Edit loan is grouped into identity and terms with no ambiguous header Close edit.
  await page.getByRole('button', { name: 'Edit loan' }).click();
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
  await expect(page.getByText('E2E Bank Updated')).toBeVisible();

  await page.locator('.detail-card', { hasText: 'Payment schedule' }).click();
  await expect(page).toHaveURL(/#schedule$/);
  const schedule = page.getByRole('region', { name: 'Payment schedule' });
  await expect(schedule).toBeVisible();
  await expect(schedule.locator('tbody tr')).toHaveCount(12);

  await page.getByRole('button', { name: 'Record payment' }).click();
  await expect(page).toHaveURL(/#record-payment$/);
  await expect(page.getByRole('heading', { name: 'Record payment' })).toBeVisible();
  const paymentTypes = page.getByRole('group', { name: 'Payment type' });
  await expect(paymentTypes.getByRole('button', { name: 'EMI due' })).toHaveAttribute(
    'aria-pressed',
    'true',
  );
  await paymentTypes.getByRole('button', { name: 'Partial / custom' }).click();
  await expect(page.locator('#pay-amount')).toBeVisible();
  await expect(page.locator('#pay-date')).toHaveCount(0);
  await paymentTypes.getByRole('button', { name: 'Dated payment' }).click();
  await expect(page.locator('#pay-date')).toBeVisible();
  await paymentTypes.getByRole('button', { name: 'EMI due' }).click();
  await page.getByRole('button', { name: 'Confirm EMI paid' }).click();
  await expect(page.locator('.notice').filter({ hasText: /EMI #1/ })).toContainText(
    'marked paid.',
  );
  await page.getByRole('link', { name: 'Loan overview' }).click();
  await page.locator('.detail-card', { hasText: 'Payment schedule' }).click();
  await expect(schedule).toBeVisible();
  await expect(schedule.locator('tbody tr')).toHaveCount(11);

  await page.getByRole('link', { name: 'Loan overview' }).click();
  await expect(page).toHaveURL(/\/loans\/\d+$/);
  await page.locator('.detail-card', { hasText: 'Prepayment' }).click();
  await expect(page).toHaveURL(/#prepayment$/);
  await page.locator('#prepay-amount').fill('10000');
  await page.getByRole('button', { name: 'Record prepayment' }).click();
  await expect(
    page.locator('.notice').filter({ hasText: 'Prepayment of ₹10,000 recorded.' }),
  ).toBeVisible();

  await page.getByRole('link', { name: 'Loan overview' }).click();
  await expect(page.locator('.detail-card', { hasText: 'Payments' })).toBeVisible();
  await page.locator('.detail-card', { hasText: 'Payments' }).click();
  await expect(page).toHaveURL(/#payments$/);
  await expect(page.getByRole('heading', { name: 'Payments', exact: true })).toBeVisible();
  await expect(
    page
      .locator('#payments')
      .getByText('Prepayment', { exact: true })
      .first(),
  ).toBeVisible();

  // After a payment, loan terms are locked and the edit form explains why up front.
  await page.getByRole('link', { name: 'Loan overview' }).click();
  await page.getByRole('button', { name: 'Edit loan' }).click();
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

  const loanId = Number(new URL(page.url()).pathname.split('/').pop());
  const payments = await apiGetJson<PaymentRow[]>(page, `/api/v1/loans/${loanId}/payments`);
  expect(payments).toHaveLength(2);
  expect(payments.some((payment) => payment.is_prepayment && payment.amount_paise === 1_000_000)).toBe(
    true,
  );
});
