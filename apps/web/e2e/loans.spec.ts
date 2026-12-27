import { apiGetJson, E2E_NAME, expect, test, uniqueSuffix } from './support';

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
  await expect(page.getByRole('heading', { name: 'Add loan', exact: true })).toBeFocused();
  await page.keyboard.press('Escape');
  await expect(page.locator('#loan-name')).toHaveCount(0);
  await expect(addLoanButton).toBeFocused();
  await addLoanButton.click();
  await expect(page.getByRole('heading', { name: 'Add loan', exact: true })).toBeFocused();
  await expect(page.locator('#loan-name')).toBeVisible();
  await expect(page.locator('#loan-owner option', { hasText: E2E_NAME })).toHaveCount(1);
  await page.locator('#loan-type').selectOption('personal');
  await page.locator('#loan-name').fill(loanName);
  await page.locator('#loan-lender').fill('E2E Bank');
  await page.locator('#loan-owner').selectOption(E2E_NAME);
  await page.locator('#loan-principal').fill('120000');
  await page.locator('#loan-rate').fill('12');
  await page.locator('#loan-tenure').fill('12');
  await page.locator('section.panel form').getByRole('button', { name: 'Add loan' }).click();

  await expect(page.locator('.notice')).toContainText(`${loanName} added.`);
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
  await expect(page.getByRole('heading', { name: 'Edit loan' })).toBeVisible();
  await expect(page.getByRole('heading', { name: 'Loan identity' })).toBeVisible();
  await expect(page.getByRole('heading', { name: 'Loan terms' })).toBeVisible();
  await expect(page.getByRole('button', { name: 'Close edit' })).toHaveCount(0);
  await page.locator('#edit-loan-lender').fill('E2E Bank Updated');
  await page.locator('section.panel form').getByRole('button', { name: 'Save changes' }).click();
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
  await expect(page.getByRole('heading', { name: 'Loan identity' })).toBeVisible();
  await expect(page.getByRole('heading', { name: 'Loan terms' })).toHaveCount(0);
  await expect(page.locator('.edit-note')).toContainText('are locked');
  await expect(page.locator('.edit-note')).toContainText('close and re-add the loan');
  await expect(page.locator('#edit-loan-lender')).toBeVisible();
  await expect(page.locator('#edit-loan-principal')).toHaveCount(0);
  await page.getByRole('button', { name: 'Cancel' }).click();
  await expect(page).toHaveURL(/\/loans\/\d+$/);

  const loanId = Number(new URL(page.url()).pathname.split('/').pop());
  const payments = await apiGetJson<PaymentRow[]>(page, `/api/v1/loans/${loanId}/payments`);
  expect(payments).toHaveLength(2);
  expect(payments.some((payment) => payment.is_prepayment && payment.amount_paise === 1_000_000)).toBe(
    true,
  );
});
