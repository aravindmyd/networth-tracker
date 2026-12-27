import { E2E_NAME, expect, test, uniqueSuffix } from './support';

test('create an insurance policy and mark the premium paid to advance renewal', async ({ page }) => {
  const policyName = `E2E Life ${uniqueSuffix()}`;
  await page.goto('/insurance');
  await expect(page.getByRole('heading', { name: 'Insurance' })).toBeVisible();
  await page.getByRole('button', { name: 'Add policy' }).first().click();
  await expect(page.locator('#policy-name')).toBeVisible();
  await expect(page.locator('#policy-owner option', { hasText: E2E_NAME })).toHaveCount(1);

  await page.locator('#policy-category').selectOption('life');
  await page.locator('#policy-name').fill(policyName);
  await page.locator('#policy-owner').selectOption(E2E_NAME);
  await page.locator('#policy-insurer').fill('E2E Insurance');
  await page.locator('#policy-number').fill(`E2E-POL-${uniqueSuffix()}`);
  await page.locator('#policy-covered').fill(E2E_NAME);
  await page.locator('#policy-premium').fill('12000');
  await page.locator('#policy-frequency').selectOption('annual');
  await page.locator('#policy-next-due').fill('2090-01-15');
  await page.locator('section.panel form').getByRole('button', { name: 'Add policy' }).click();

  await expect(page.locator('.notice')).toContainText(`${policyName} added.`);
  const row = page.locator('.insurance-table tbody tr').filter({ hasText: policyName });
  await expect(row).toBeVisible();
  await expect(row).toContainText('15 Jan 2090');

  await page.getByRole('button', { name: `Actions for ${policyName}` }).first().click();
  await page.getByRole('menuitem', { name: 'Mark premium paid' }).click();
  await expect(page.locator('.notice')).toContainText(
    `Premium of ₹12,000 recorded for ${policyName}.`,
  );
  await expect(row).toContainText('15 Jan 2091');
});
