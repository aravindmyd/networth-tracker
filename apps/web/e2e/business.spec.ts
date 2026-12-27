import { E2E_NAME, expect, test, uniqueSuffix } from './support';

test('create a business and record profit, withdrawal and member statement', async ({ page }) => {
  const suffix = uniqueSuffix();
  const businessName = `E2E Business ${suffix}`;

  await page.goto('/businesses');
  await expect(page.getByRole('heading', { name: 'Businesses' })).toBeVisible();
  await page.getByRole('link', { name: 'Add business' }).first().click();
  await expect(page).toHaveURL(/\/assets\?category=business&new=1$/);
  await expect(page.locator('#asset-name')).toBeVisible();
  await expect(page.locator('#asset-category')).toHaveValue('business');
  await expect(page.locator('#asset-owner option', { hasText: E2E_NAME })).toHaveCount(1);

  await page.locator('#asset-name').fill(businessName);
  await page.locator('#asset-owner').selectOption(E2E_NAME);
  await page.locator('#asset-invested').fill('100000');
  await page.locator('#asset-acquired').fill('2020-01-01');
  await page.locator('#asset-notes').fill('E2E business');
  await page.locator('section.panel form').getByRole('button', { name: 'Add asset' }).click();

  await expect(page.locator('.notice')).toContainText(`${businessName} added.`);
  await page.getByRole('link', { name: businessName, exact: true }).click();
  await expect(page).toHaveURL(/\/businesses\/\d+$/);
  await expect(page.getByRole('heading', { name: businessName, exact: true })).toBeVisible();
  await expect(page.locator('.business-summary')).toContainText('₹1,00,000');

  await page.getByRole('button', { name: /^Transactions \(1\)$/ }).click();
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

  await expect(page.locator('.business-summary')).toContainText('₹1,15,000');
  const statement = page.locator('.business-transactions-section');
  await expect(statement).toContainText('E2E profit');
  await expect(statement).toContainText('E2E withdrawal');
  await expect(page.getByRole('button', { name: /^Transactions \(3\)$/ })).toBeVisible();

  await page.getByRole('button', { name: /^Members \(1\)$/ }).click();
  const members = page.getByRole('region', { name: 'Family member capital accounts' });
  await expect(members).toBeVisible();
  await expect(members).toContainText(E2E_NAME);
  await expect(members).toContainText('₹1,15,000');

  await page.goto('/businesses');
  await expect(page.getByRole('link', { name: businessName, exact: true })).toBeVisible();
});
