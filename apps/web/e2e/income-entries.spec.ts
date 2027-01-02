import { assertNoHorizontalOverflow, expect, test, uniqueSuffix } from './support';

for (const viewport of [
  { name: 'desktop', width: 1440, height: 960 },
  { name: 'mobile', width: 390, height: 844 },
]) {
  test(`itemized income entries split, edit, and delete on ${viewport.name}`, async ({ page }) => {
    const errors: string[] = [];
    page.on('pageerror', (err) => errors.push(err.message));
    page.on('console', (msg) => {
      if (msg.type() === 'error') errors.push(msg.text());
    });

    await page.setViewportSize({ width: viewport.width, height: viewport.height });
    await page.goto('/expenses');
    await page
      .getByRole('group', { name: 'Expense sections' })
      .getByRole('button', { name: 'Reports' })
      .click();

    // Navigate to next month so each run starts with an empty income bucket.
    await page.getByRole('button', { name: 'Next month' }).click();
    await expect(page.locator('.exp-reports-stats')).toBeVisible();
    await page.locator('.exp-reports-stats').getByRole('button', { name: 'Manage' }).click();

    const dialog = page.getByRole('dialog', { name: /^Income for / });
    await expect(dialog).toBeVisible();

    const suffix = uniqueSuffix();
    const salaryLabel = `Salary ${suffix}`;
    const freelanceLabel = `Freelance ${suffix}`;

    // Add Salary entry.
    await dialog.locator('#inc-label').fill(salaryLabel);
    await dialog.locator('#inc-category').selectOption('salary');
    await dialog.locator('#inc-amount').fill('100000');
    await dialog.getByRole('button', { name: 'Add income entry' }).click();
    await expect(dialog.getByLabel('Income entries').getByText(salaryLabel)).toBeVisible();

    // Add Freelance entry.
    await dialog.locator('#inc-label').fill(freelanceLabel);
    await dialog.locator('#inc-category').selectOption('freelance');
    await dialog.locator('#inc-amount').fill('25000');
    await dialog.locator('#inc-note').fill('Acme invoice');
    await dialog.getByRole('button', { name: 'Add income entry' }).click();
    await expect(dialog.getByLabel('Income entries').getByText(freelanceLabel)).toBeVisible();

    // Category split pills and total appear inside the modal.
    const splitPills = dialog.getByLabel('Income category split');
    await expect(splitPills).toContainText('Salary');
    await expect(splitPills).toContainText('Freelance');
    await expect(dialog.locator('.exp-income-total')).toContainText('1,25,000');
    await assertNoHorizontalOverflow(page, `${viewport.name} income modal`);

    // Close modal and check the compact split summary on the Reports Income card
    // and the Income by category breakdown card.
    await page.keyboard.press('Escape');
    await expect(dialog).toBeHidden();
    await expect(page.locator('.exp-reports-stats .exp-income-split-hint')).toContainText(
      'Salary · Freelance',
    );
    const incomeChart = page.locator('.exp-income-breakdown-panel');
    await expect(incomeChart).toBeVisible();
    await expect(incomeChart.getByRole('heading', { name: 'Income by category' })).toBeVisible();
    await expect(incomeChart.getByRole('button', { name: 'Manage income' })).toBeVisible();
    await expect(incomeChart).toContainText('Salary');
    await expect(incomeChart).toContainText('80.0%');
    await expect(incomeChart).toContainText('Freelance');
    await expect(incomeChart).toContainText('20.0%');
    await assertNoHorizontalOverflow(page, `${viewport.name} reports income split`);

    // Reopen modal via Manage income link, edit Freelance amount to 30000.
    await incomeChart.getByRole('button', { name: 'Manage income' }).click();
    await expect(dialog).toBeVisible();
    await dialog.getByRole('button', { name: `Edit ${freelanceLabel}` }).click();
    await expect(dialog.locator('#inc-label')).toHaveValue(freelanceLabel);
    await dialog.locator('#inc-amount').fill('30000');
    await dialog.getByRole('button', { name: 'Save changes' }).click();
    await expect(dialog.locator('.exp-income-total')).toContainText('1,30,000');

    // Delete both entries to leave the bucket clean.
    await dialog.getByRole('button', { name: `Delete ${freelanceLabel}` }).click();
    await expect(dialog.getByLabel('Income entries').getByText(freelanceLabel)).toHaveCount(0);
    await expect(dialog.locator('.exp-income-total')).toContainText('1,00,000');

    await dialog.getByRole('button', { name: `Delete ${salaryLabel}` }).click();
    await expect(dialog.getByLabel('Income entries')).toHaveCount(0);
    await expect(dialog.locator('.exp-income-total')).toContainText('0');

    // Close modal and confirm the Income by category card hides when month has no entries.
    await page.keyboard.press('Escape');
    await expect(dialog).toBeHidden();
    await expect(page.locator('.exp-income-breakdown-panel')).toHaveCount(0);

    expect(errors).toEqual([]);
  });

  test(`settings itemized income entries add, edit, and delete on ${viewport.name}`, async ({
    page,
  }) => {
    const errors: string[] = [];
    page.on('pageerror', (err) => errors.push(err.message));
    page.on('console', (msg) => {
      if (msg.type() === 'error') errors.push(msg.text());
    });

    await page.setViewportSize({ width: viewport.width, height: viewport.height });
    await page.goto('/settings#income');

    const section = page.locator('#income');
    await expect(section.getByRole('heading', { name: 'Monthly income' })).toBeVisible();
    const panel = section.locator('.exp-income-settings-panel');
    await expect(panel).toBeVisible();
    await expect(panel.getByRole('heading', { name: 'Itemized income entries' })).toBeVisible();

    // Use a future month so the test starts cleanly without colliding with seeded data.
    const targetMonth = '2029-05';
    await panel.locator('#settings-inc-month').fill(targetMonth);
    await expect(panel.locator('.exp-income-total')).toContainText('0');

    const suffix = uniqueSuffix();
    const salaryLabel = `Settings Salary ${suffix}`;
    const bonusLabel = `Settings Bonus ${suffix}`;

    // Add Salary entry.
    await panel.locator('#settings-inc-label').fill(salaryLabel);
    await panel.locator('#settings-inc-category').selectOption('salary');
    await panel.locator('#settings-inc-amount').fill('90000');
    await panel.getByRole('button', { name: 'Add income entry' }).click();
    await expect(panel.getByLabel('Income entries').getByText(salaryLabel)).toBeVisible();

    // Add Bonus entry.
    await panel.locator('#settings-inc-label').fill(bonusLabel);
    await panel.locator('#settings-inc-category').selectOption('bonus');
    await panel.locator('#settings-inc-amount').fill('10000');
    await panel.getByRole('button', { name: 'Add income entry' }).click();
    await expect(panel.getByLabel('Income entries').getByText(bonusLabel)).toBeVisible();

    const splitPills = panel.getByLabel('Income category split');
    await expect(splitPills).toContainText('Salary');
    await expect(splitPills).toContainText('Bonus');
    await expect(panel.locator('.exp-income-total')).toContainText('1,00,000');
    await assertNoHorizontalOverflow(page, `${viewport.name} settings income entries`);

    // Edit Bonus amount to 15000.
    await panel.getByRole('button', { name: `Edit ${bonusLabel}` }).click();
    await expect(panel.locator('#settings-inc-label')).toHaveValue(bonusLabel);
    await panel.locator('#settings-inc-amount').fill('15000');
    await panel.getByRole('button', { name: 'Save changes' }).click();
    await expect(panel.locator('.exp-income-total')).toContainText('1,05,000');

    // Delete both entries to keep data clean.
    await panel.getByRole('button', { name: `Delete ${bonusLabel}` }).click();
    await expect(panel.getByLabel('Income entries').getByText(bonusLabel)).toHaveCount(0);
    await expect(panel.locator('.exp-income-total')).toContainText('90,000');

    await panel.getByRole('button', { name: `Delete ${salaryLabel}` }).click();
    await expect(panel.getByLabel('Income entries')).toHaveCount(0);
    await expect(panel.locator('.exp-income-total')).toContainText('0');

    expect(errors).toEqual([]);
  });
}
