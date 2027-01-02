import { apiPost, assertNoHorizontalOverflow, expect, test, uniqueSuffix } from './support';

test('webhook ingest flows into Expenses Inbox confirm/ignore and Settings Email ingest card', async ({
  page,
}) => {
  const consoleErrors: string[] = [];
  page.on('console', (msg) => {
    if (msg.type() === 'error') consoleErrors.push(msg.text());
  });

  const tag = uniqueSuffix();
  const debitMerchant = `Swiggy ${tag}`;
  const ignoreMerchant = `Spotify ${tag}`;

  // Queue two items via the SMS webhook (and verify an OTP is dropped).
  const otpRes = await apiPost(page, '/api/v1/ingest/message', {
    source: 'sms',
    sender: 'HDFCBK',
    body: 'Your OTP is 482910 for Rs. 500.00 txn. Do not share.',
  });
  expect(otpRes.ok()).toBeTruthy();
  const otpBody = await otpRes.json();
  expect(otpBody.status).toBe('dropped');

  const debitRes = await apiPost(page, '/api/v1/ingest/message', {
    source: 'sms',
    sender: 'HDFCBK',
    body: `Rs. 1,250.00 debited from A/c XX1234 at ${debitMerchant} on 02-01-2027.`,
  });
  expect(debitRes.ok()).toBeTruthy();
  const debitBody = await debitRes.json();
  expect(debitBody.status).toBe('queued');

  const ignoreRes = await apiPost(page, '/api/v1/ingest/message', {
    source: 'sms',
    sender: 'AXISBK',
    body: `INR 299.00 spent on Axis Bank Credit Card ending 4321 at ${ignoreMerchant} on 02-01-2027.`,
  });
  expect(ignoreRes.ok()).toBeTruthy();
  const ignoreBody = await ignoreRes.json();
  expect(ignoreBody.status).toBe('queued');

  // Visit Expenses -> Inbox tab shows pending count badge.
  await page.goto('/expenses');
  const inboxTab = page.getByRole('button', { name: /Inbox/i });
  await expect(inboxTab).toBeVisible();
  await expect(inboxTab).toContainText(/\d+/);
  await inboxTab.click();

  const debitCard = page.locator('article', { hasText: debitMerchant });
  const ignoreCard = page.locator('article', { hasText: ignoreMerchant });
  await expect(debitCard).toBeVisible();
  await expect(ignoreCard).toBeVisible();

  await assertNoHorizontalOverflow(page, 'Expenses Inbox desktop');

  // Confirm debit -> logs Expense and removes from Pending list.
  await debitCard.getByRole('button', { name: 'Confirm' }).click();
  await expect(page.getByText(new RegExp(`Confirmed.*${debitMerchant}`, 'i'))).toBeVisible();
  await expect(debitCard).toHaveCount(0);

  // Ignore second item -> removes from Pending list.
  await ignoreCard.getByRole('button', { name: 'Ignore' }).click();
  await expect(page.getByText(new RegExp(`Ignored.*${ignoreMerchant}`, 'i'))).toBeVisible();
  await expect(ignoreCard).toHaveCount(0);

  // Settings -> Import & export shows Email ingest card and UI config form.
  await page.goto('/settings#import-export');
  const ingestCard = page.locator('#email-ingest');
  await expect(ingestCard).toBeVisible();
  await expect(ingestCard.getByRole('heading', { name: 'Email ingest' })).toBeVisible();
  await expect(ingestCard).toContainText('Not configured');
  await assertNoHorizontalOverflow(page, 'Settings Email ingest desktop');

  // Expand config form, apply Gmail preset, save, verify password is not leaked.
  await ingestCard.getByRole('button', { name: 'Configure email ingest' }).click();
  await ingestCard.getByRole('button', { name: 'Gmail' }).click();
  await expect(ingestCard.getByLabel('IMAP host')).toHaveValue('imap.gmail.com');
  await ingestCard.getByLabel('Username').fill(`e2e-imap-${tag}@gmail.com`);
  await ingestCard.getByLabel('App password').fill('super-secret-e2e-pw');
  await ingestCard.getByRole('button', { name: 'Save settings' }).click();
  await expect(ingestCard.getByText(/encrypted at rest/i)).toBeVisible();
  await expect(ingestCard.getByLabel('App password')).toHaveValue('');
  await expect(ingestCard.getByLabel('App password')).toHaveAttribute(
    'placeholder',
    /Saved \(leave blank to keep\)/i,
  );
  await expect(ingestCard).toContainText('UI');
  await expect(ingestCard.getByRole('button', { name: 'Test connection' })).toBeVisible();
  await expect(ingestCard).not.toContainText('super-secret-e2e-pw');

  // Clean up saved UI config.
  await ingestCard.getByRole('button', { name: 'Clear saved config' }).click();
  await expect(ingestCard).toContainText('Not configured');

  // Mobile viewport overflow check.
  await page.setViewportSize({ width: 390, height: 844 });
  await page.goto('/expenses');
  await page.getByRole('button', { name: /Inbox/i }).click();
  await assertNoHorizontalOverflow(page, 'Expenses Inbox mobile');

  expect(consoleErrors).toEqual([]);
});
