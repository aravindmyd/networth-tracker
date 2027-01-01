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

    // Close modal and check the compact split summary on the Reports Income card.
    await page.keyboard.press('Escape');
    await expect(dialog).toBeHidden();
    await expect(page.locator('.exp-reports-stats .exp-income-split-hint')).toContainText(
      'Salary · Freelance',
    );
    await assertNoHorizontalOverflow(page, `${viewport.name} reports income split`);

    // Reopen modal, edit Freelance amount to 30000.
    await page.locator('.exp-reports-stats').getByRole('button', { name: 'Manage' }).click();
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

    expect(errors).toEqual([]);
  });
}
