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
  await page.getByRole('button', { name: 'Add loan' }).first().click();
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

  await page.locator('.detail-card', { hasText: 'Payment schedule' }).click();
  await expect(page).toHaveURL(/#schedule$/);
  const schedule = page.getByRole('region', { name: 'Payment schedule' });
  await expect(schedule).toBeVisible();
  await expect(schedule.locator('tbody tr')).toHaveCount(12);

  await page.getByRole('button', { name: 'Mark EMI paid' }).click();
  await expect(page.getByRole('heading', { name: 'Mark EMI paid?' })).toBeVisible();
  await page.getByRole('button', { name: 'Confirm EMI paid' }).click();
  await expect(page.locator('.notice').filter({ hasText: /EMI #1/ })).toContainText(
    'marked paid.',
  );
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

  const loanId = Number(new URL(page.url()).pathname.split('/').pop());
  const payments = await apiGetJson<PaymentRow[]>(page, `/api/v1/loans/${loanId}/payments`);
  expect(payments).toHaveLength(2);
  expect(payments.some((payment) => payment.is_prepayment && payment.amount_paise === 1_000_000)).toBe(
    true,
  );
});
