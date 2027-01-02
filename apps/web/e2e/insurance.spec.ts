import {
  assertTableHeaderLayout,
  E2E_NAME,
  expect,
  expectRowMenuActions,
  test,
  uniqueSuffix,
} from './support';

test('create an insurance policy, view details, filter, and mark the premium paid to advance renewal', async ({ page }) => {
  const policyName = `E2E Life ${uniqueSuffix()}`;
  const policyNumber = `E2E-POL-${uniqueSuffix()}`;
  await page.goto('/insurance');
  await expect(page.getByRole('heading', { name: 'Insurance' })).toBeVisible();
  await page.getByRole('button', { name: 'Add policy' }).first().click();
  const addDialog = page.getByRole('dialog', { name: 'Add policy' });
  await expect(addDialog).toBeVisible();
  await expect(
    addDialog.getByRole('heading', { name: 'Add policy', exact: true }),
  ).toBeFocused();
  await expect(addDialog.locator('#policy-name')).toBeVisible();
  await expect(addDialog.locator('#policy-owner option', { hasText: E2E_NAME })).toHaveCount(1);

  await addDialog.locator('#policy-category').selectOption('life');
  await addDialog.locator('#policy-name').fill(policyName);
  await addDialog.locator('#policy-owner').selectOption(E2E_NAME);
  await addDialog.locator('#policy-insurer').fill('E2E Insurance');
  await addDialog.locator('#policy-number').fill(policyNumber);
  await addDialog.locator('#policy-covered').fill(E2E_NAME);
  await addDialog.locator('#policy-premium').fill('12000');
  await addDialog.locator('#policy-frequency').selectOption('annual');
  await addDialog.locator('#policy-next-due').fill('2090-01-15');
  await addDialog.getByRole('button', { name: 'Add policy' }).click();
  await expect(addDialog).toBeHidden();

  await expect(page.locator('.notice')).toContainText(`${policyName} added.`);
  const row = page.locator('.insurance-table tbody tr').filter({ hasText: policyName });
  await expect(row).toBeVisible();
  await expect(row).toContainText('15 Jan 2090');
  await assertTableHeaderLayout(page, '.insurance-table', 'Insurance table', {
    numericHeaders: ['Premium (annual)', 'Next due'],
  });
  const nextDueHeader = page.locator('.insurance-table thead th').filter({ hasText: 'Next due' });
  await expect(nextDueHeader).toHaveAttribute('aria-sort', 'ascending');
  await nextDueHeader.getByRole('button', { name: 'Next due' }).click();
  await expect(nextDueHeader).toHaveAttribute('aria-sort', 'descending');
  const premiumHeader = page.locator('.insurance-table thead th').filter({ hasText: 'Premium (annual)' });
  await premiumHeader.getByRole('button', { name: 'Premium (annual)' }).click();
  await expect(premiumHeader).toHaveAttribute('aria-sort', 'descending');
  await expect(nextDueHeader).toHaveAttribute('aria-sort', 'none');
  await expect(
    row.getByRole('button', { name: `Record paid for ${policyName}` }),
  ).toBeVisible();
  await expectRowMenuActions(
    page,
    row.getByRole('button', { name: `Actions for ${policyName}` }),
    ['View details', 'Edit policy', 'Documents', 'Delete policy'],
    'Insurance desktop row menu',
    { dangerLast: true },
  );

  // Filter by search and clear recovery action.
  const search = page.getByRole('searchbox', { name: 'Search policies' });
  await search.fill(policyNumber);
  await expect(row).toBeVisible();
  await search.fill('no-such-policy-xyz');
  await expect(page.getByText('No policies match your search')).toBeVisible();
  await page.getByRole('button', { name: 'Clear filters' }).click();
  await expect(search).toHaveValue('');
  await expect(row).toBeVisible();

  // Delete confirmation focuses its heading and Escape returns focus to the row actions trigger.
  const actionsButton = page
    .getByRole('button', { name: `Actions for ${policyName}` })
    .first();
  await actionsButton.click();
  await page.getByRole('menuitem', { name: 'Delete policy' }).click();
  await expect(
    page.getByRole('heading', { name: `Delete ${policyName} permanently?` }),
  ).toBeFocused();
  await page.keyboard.press('Escape');
  await expect(
    page.getByRole('heading', { name: `Delete ${policyName} permanently?` }),
  ).toHaveCount(0);
  await expect(actionsButton).toBeFocused();

  // Open focused policy details sheet and verify key fields + actions.
  await row.getByRole('button', { name: policyName, exact: true }).click();
  const dialog = page.getByRole('dialog', { name: policyName });
  await expect(dialog).toBeVisible();
  await expect(dialog).toContainText('E2E Insurance');
  await expect(dialog).toContainText(policyNumber);
  await expect(dialog).toContainText('Family member');
  await expect(dialog.getByRole('button', { name: 'Record premium paid' })).toBeVisible();
  await expect(dialog.getByRole('button', { name: 'Delete policy' })).toHaveCount(0);
  await dialog.getByRole('button', { name: 'More actions' }).click();
  const deletePolicyItem = page.getByRole('menuitem', { name: 'Delete policy' });
  await expect(deletePolicyItem).toHaveClass(/is-danger/);
  await page.keyboard.press('Escape');
  await expect(deletePolicyItem).toHaveCount(0);
  await expect(dialog).toBeVisible();
  await dialog.getByRole('button', { name: 'Close dialog' }).click();

  await row.getByRole('button', { name: `Record paid for ${policyName}` }).click();
  await expect(page.locator('.notice')).toContainText(
    `Premium of ₹12,000 recorded for ${policyName}.`,
  );
  await expect(row).toContainText('15 Jan 2091');

  await page.setViewportSize({ width: 390, height: 844 });
  const mobilePolicyCard = page.locator('.insurance-mobile-list .mobile-card', {
    hasText: policyName,
  });
  await expect(mobilePolicyCard).toBeVisible();
  await expect(page.getByRole('combobox', { name: 'Sort policies' })).toBeVisible();
  await expect(
    mobilePolicyCard.getByRole('button', { name: `Record paid for ${policyName}` }),
  ).toBeVisible();
  await expectRowMenuActions(
    page,
    mobilePolicyCard.getByRole('button', { name: `Actions for ${policyName}` }),
    ['View details', 'Edit policy', 'Documents', 'Delete policy'],
    'Insurance mobile card menu',
    { dangerLast: true },
  );
  await page.setViewportSize({ width: 1440, height: 1000 });
});

test('create a triennial policy, verify annualized display, and advance renewal by 3 years', async ({ page }) => {
  const policyName = `E2E Triennial ${uniqueSuffix()}`;
  await page.goto('/insurance');
  await expect(page.getByRole('heading', { name: 'Insurance' })).toBeVisible();
  await page.getByRole('button', { name: 'Add policy' }).first().click();
  const addDialog = page.getByRole('dialog', { name: 'Add policy' });
  await expect(addDialog).toBeVisible();

  await addDialog.locator('#policy-category').selectOption('health');
  await addDialog.locator('#policy-name').fill(policyName);
  await addDialog.locator('#policy-owner').selectOption(E2E_NAME);
  await addDialog.locator('#policy-premium').fill('30000');
  await addDialog.locator('#policy-frequency').selectOption('triennial');
  await addDialog.locator('#policy-next-due').fill('2090-01-15');
  await addDialog.getByRole('button', { name: 'Add policy' }).click();
  await expect(addDialog).toBeHidden();

  const row = page.locator('.insurance-table tbody tr').filter({ hasText: policyName });
  await expect(row).toBeVisible();
  await expect(row).toContainText('₹10,000');
  await expect(row).toContainText('₹30,000 every 3 years');
  await expect(row).toContainText('15 Jan 2090');

  await row.getByRole('button', { name: `Record paid for ${policyName}` }).click();
  await expect(page.locator('.notice')).toContainText(
    `Premium of ₹30,000 recorded for ${policyName}.`,
  );
  await expect(row).toContainText('15 Jan 2093');
});
