import {
  assertTableHeaderLayout,
  E2E_NAME,
  expect,
  expectRowMenuActions,
  test,
  uniqueSuffix,
} from './support';

test('create a business and record profit, withdrawal and member statement', async ({ page }) => {
  const suffix = uniqueSuffix();
  const businessName = `E2E Business ${suffix}`;

  await page.goto('/businesses');
  await expect(page.getByRole('heading', { name: 'Businesses' })).toBeVisible();
  await page.getByRole('button', { name: 'Add business' }).first().click();
  await expect(page).toHaveURL(/\/businesses\?new=1$/);
  const addDialog = page.getByRole('dialog', { name: 'Add business' });
  await expect(addDialog).toBeVisible();
  await expect(addDialog.locator('#business-name')).toBeVisible();
  await expect(addDialog.locator('#business-owner option', { hasText: E2E_NAME })).toHaveCount(1);

  await addDialog.locator('#business-name').fill(businessName);
  await addDialog.locator('#business-owner').selectOption(E2E_NAME);
  await addDialog.locator('#business-invested').fill('100000');
  await addDialog.locator('#business-acquired').fill('2020-01-01');
  await expect(addDialog.locator('#business-notes')).toBeHidden();
  await addDialog.getByRole('button', { name: 'Add notes' }).click();
  await addDialog.locator('#business-notes').fill('E2E business');
  await addDialog.getByRole('button', { name: 'Add business' }).click();
  await expect(addDialog).toBeHidden();

  await expect(page.locator('.notice')).toContainText(`${businessName} added.`);
  await page.getByRole('link', { name: businessName, exact: true }).click();
  await expect(page).toHaveURL(/\/businesses\/\d+$/);
  await expect(page.getByRole('heading', { name: businessName, exact: true })).toBeVisible();
  await expect(page.locator('.business-summary')).toContainText('₹1,00,000');

  await page.locator('a[href$="#transactions"]').click();
  await expect(page).toHaveURL(/\/businesses\/\d+#transactions$/);
  await page.getByRole('button', { name: 'Add transaction' }).click();
  let dialog = page.getByRole('dialog', { name: 'Add transaction' });
  await expect(dialog).toBeVisible();
  await dialog.locator('#txn-kind').selectOption('profit');
  await dialog.locator('#txn-owner').selectOption(E2E_NAME);
  await dialog.locator('#txn-amount').fill('30000');
  await dialog.locator('#txn-reinvested').fill('20000');
  await dialog.locator('#txn-date').fill('2021-03-01');
  await dialog.locator('#txn-note').fill('E2E profit');
  await dialog.getByRole('button', { name: 'Add transaction', exact: true }).click();
  await expect(page.locator('.notice')).toContainText(
    'Profit of ₹30,000 recorded for Aarav — ₹20,000 reinvested, ₹10,000 taken out.',
  );
  await expect(dialog).toBeHidden();

  await page.getByRole('button', { name: 'Add transaction' }).click();
  dialog = page.getByRole('dialog', { name: 'Add transaction' });
  await expect(dialog).toBeVisible();
  await dialog.locator('#txn-kind').selectOption('capital_withdrawal');
  await dialog.locator('#txn-owner').selectOption(E2E_NAME);
  await dialog.locator('#txn-amount').fill('5000');
  await dialog.locator('#txn-date').fill('2021-04-01');
  await dialog.locator('#txn-note').fill('E2E withdrawal');
  await dialog.getByRole('button', { name: 'Add transaction', exact: true }).click();
  await expect(page.locator('.notice')).toContainText(
    `Capital withdrawal of ₹5,000 recorded for Aarav from ${businessName}.`,
  );
  await expect(dialog).toBeHidden();

  const statement = page.locator('.business-transactions-section');
  await expect(statement).toContainText('E2E profit');
  await expect(statement).toContainText('E2E withdrawal');
  await expect(statement).toContainText('₹1,15,000');
  await assertTableHeaderLayout(
    page,
    '[aria-label="Business transactions table"] table',
    'Business transactions table',
    {
      numericHeaders: ['Investment', 'Reinvested', 'Taken out', 'Withdrawn', 'Balance after'],
    },
  );

  await page.getByRole('link', { name: businessName }).click();
  await expect(page.locator('.business-summary')).toContainText('₹1,15,000');

  await page.locator('.business-detail-page .detail-card[href$="#members"]').click();
  await expect(page).toHaveURL(/\/businesses\/\d+#members$/);
  const members = page.getByRole('region', { name: 'Family member capital accounts' });
  await expect(members).toBeVisible();
  await expect(members).toContainText(E2E_NAME);
  await expect(members).toContainText('₹1,15,000');

  await page.goto('/businesses');
  const businessLink = page.getByRole('link', { name: businessName, exact: true });
  await expect(businessLink).toBeVisible();
  await assertTableHeaderLayout(page, '.businesses-table', 'Businesses table', {
    numericHeaders: ['Family members', 'Capital', 'Invested', 'Profit earned', 'XIRR'],
  });
  await expectRowMenuActions(
    page,
    page
      .locator('.businesses-table tbody tr', { hasText: businessName })
      .getByRole('button', { name: `Actions for ${businessName}` }),
    ['View details', 'Open transactions', 'Edit business'],
    'Businesses desktop row menu',
  );

  const businessSearch = page.getByRole('searchbox', { name: 'Search businesses' });
  await businessSearch.fill('no-such-business-xyz');
  await expect(page.getByText('No businesses match your search')).toBeVisible();
  await page.getByRole('button', { name: 'Clear filters' }).click();
  await expect(businessSearch).toHaveValue('');
  await expect(businessLink).toBeVisible();

  await page.setViewportSize({ width: 390, height: 844 });
  const mobileBusinessCard = page.locator('.businesses-mobile-list .mobile-card', {
    hasText: businessName,
  });
  await expect(mobileBusinessCard).toBeVisible();
  await expectRowMenuActions(
    page,
    mobileBusinessCard.getByRole('button', { name: `Actions for ${businessName}` }),
    ['View details', 'Open transactions', 'Edit business'],
    'Businesses mobile card menu',
  );
  await page.setViewportSize({ width: 1440, height: 1000 });
});
