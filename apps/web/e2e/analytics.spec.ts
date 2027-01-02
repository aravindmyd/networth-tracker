import { apiPost, assertNoHorizontalOverflow, E2E_NAME, expect, test, uniqueSuffix } from './support';

function kolkataMonth(): string {
  return new Intl.DateTimeFormat('en-CA', {
    timeZone: 'Asia/Kolkata',
    year: 'numeric',
    month: '2-digit',
  }).format(new Date());
}

test('analytics hub supports sidebar navigation, interactive cashflow, runway, and prepayment simulator', async ({
  page,
}) => {
  const consoleErrors: string[] = [];
  page.on('console', (msg) => {
    if (msg.type() === 'error') consoleErrors.push(msg.text());
  });

  const suffix = uniqueSuffix();
  const month = kolkataMonth();
  const today = new Intl.DateTimeFormat('en-CA', { timeZone: 'Asia/Kolkata' }).format(new Date());

  // Seed one income entry, one expense, one liquid asset, and one active loan via UI/API.
  await page.goto('/expenses?new=1');
  const addExp = page.getByRole('dialog', { name: 'Add expense' });
  await expect(addExp).toBeVisible();
  await addExp.locator('#exp-label').fill(`Analytics rent ${suffix}`);
  await addExp.locator('#exp-amount').fill('25000');
  await addExp.locator('#exp-category').fill(`Housing ${suffix}`);
  await addExp.getByRole('option', { name: `+ Add "Housing ${suffix}"` }).click();
  await addExp.getByRole('button', { name: 'Add expense' }).click();
  await expect(addExp).toBeHidden();

  const incomeRes = await apiPost(page, '/api/v1/income/entries', {
    label: `Analytics salary ${suffix}`,
    month,
    owner: E2E_NAME,
    amount_paise: 12_000_000,
    category: 'salary',
    received_on: today,
  });
  expect(incomeRes.ok()).toBe(true);

  const assetRes = await apiPost(page, '/api/v1/assets', {
    name: `Analytics Savings ${suffix}`,
    owner: E2E_NAME,
    category: 'bank',
    current_value_paise: 15_000_000,
    details: {},
  });
  expect(assetRes.ok()).toBe(true);

  // Create an active loan through the UI so EMI and schedule are populated identically to real users.
  await page.goto('/loans');
  await page.getByRole('button', { name: 'Add loan' }).first().click();
  const addLoan = page.getByRole('dialog', { name: 'Add loan' });
  await addLoan.locator('#loan-type').selectOption('personal');
  await addLoan.locator('#loan-name').fill(`Analytics Loan ${suffix}`);
  await addLoan.locator('#loan-owner').selectOption(E2E_NAME);
  await addLoan.locator('#loan-principal').fill('500000');
  await addLoan.locator('#loan-rate').fill('12');
  await addLoan.locator('#loan-tenure').fill('36');
  await addLoan.getByRole('button', { name: 'Add loan' }).click();
  await expect(addLoan).toBeHidden();

  // Navigate to Analytics via sidebar link under Home.
  await page.goto('/');
  const sidebarNav = page.locator('.sidebar .nav');
  const analyticsLink = sidebarNav.getByRole('link', { name: 'Analytics' });
  await expect(analyticsLink).toBeVisible();
  await analyticsLink.click();
  await expect(page).toHaveURL(/\/analytics$/);
  await expect(page.getByRole('heading', { name: 'Analytics', level: 1 })).toBeVisible();

  // Cashflow chart range toggle, hover/focus tooltip, and inline breakdown drawer.
  const cashflowSection = page.getByRole('region', { name: 'Cashflow & savings' });
  await expect(cashflowSection).toBeVisible();
  const rangeGroup = cashflowSection.getByRole('group', { name: 'Cashflow date range' });
  await rangeGroup.getByRole('button', { name: '6M' }).click();
  await expect(rangeGroup.getByRole('button', { name: '6M' })).toHaveAttribute('aria-pressed', 'true');
  await rangeGroup.getByRole('button', { name: 'FY' }).click();
  await expect(rangeGroup.getByRole('button', { name: 'FY' })).toHaveAttribute('aria-pressed', 'true');
  await rangeGroup.getByRole('button', { name: '12M' }).click();

  const slots = cashflowSection.locator('.anl-slot');
  const lastSlot = slots.last();
  await lastSlot.focus();
  await expect(cashflowSection.getByRole('tooltip')).toBeVisible();
  await lastSlot.press('Enter');
  const drawer = cashflowSection.locator('.anl-drawer');
  await expect(drawer).toBeVisible();
  await expect(drawer.getByRole('link', { name: 'Open in Expenses' })).toHaveAttribute(
    'href',
    new RegExp(`/expenses\\?month=\\d{4}-\\d{2}`),
  );
  // Full 6-line reconciliation grid is rendered inside the breakdown drawer.
  const reconciliation = drawer.getByLabel('Line-item reconciliation');
  await expect(reconciliation).toBeVisible();
  await expect(reconciliation).toContainText('Living (Needs + Wants)');
  await expect(reconciliation).toContainText('Loan EMIs');
  await expect(reconciliation).toContainText('Insurance');
  await expect(reconciliation).toContainText('Investments');
  await expect(reconciliation).toContainText('Excluded');
  await drawer.getByRole('button', { name: 'Close month breakdown' }).click();
  await expect(drawer).toBeHidden();

  // Configurable Cashflow basis chips: defaults, live formula update, Free cash switch, persistence.
  const basisGroup = cashflowSection.getByRole('group', { name: 'Include in outflow' });
  await expect(basisGroup).toBeVisible();
  const livingChip = basisGroup.getByRole('button', { name: 'Living (Needs + Wants)' });
  const loansChip = basisGroup.getByRole('button', { name: 'Loan EMIs' });
  const insuranceChip = basisGroup.getByRole('button', { name: 'Insurance' });
  const investmentsChip = basisGroup.getByRole('button', { name: /Investments/ });
  await expect(livingChip).toHaveAttribute('aria-pressed', 'true');
  await expect(livingChip).toHaveAttribute('aria-disabled', 'true');
  await expect(loansChip).toHaveAttribute('aria-pressed', 'true');
  await expect(insuranceChip).toHaveAttribute('aria-pressed', 'true');
  await expect(investmentsChip).toHaveAttribute('aria-pressed', 'false');
  await expect(cashflowSection).toContainText('Outflow = Living + Loan EMIs + Insurance');

  await loansChip.click();
  await expect(loansChip).toHaveAttribute('aria-pressed', 'false');
  await expect(cashflowSection).toContainText('Outflow = Living + Insurance');

  // Persists across reload.
  await page.reload();
  const reloadedSection = page.getByRole('region', { name: 'Cashflow & savings' });
  const reloadedGroup = reloadedSection.getByRole('group', { name: 'Include in outflow' });
  await expect(reloadedGroup.getByRole('button', { name: 'Loan EMIs' })).toHaveAttribute('aria-pressed', 'false');

  // Toggling Investments switches labels to Free cash / Free cash rate.
  const reloadedInvestments = reloadedGroup.getByRole('button', { name: /Investments/ });
  await reloadedInvestments.click();
  await expect(reloadedInvestments).toHaveAttribute('aria-pressed', 'true');
  await expect(reloadedSection).toContainText('Free cash = Income − Outflow');
  await expect(reloadedSection).toContainText('Incl. investments');

  // Reset back to defaults.
  await reloadedSection.getByRole('button', { name: 'Reset default' }).click();
  await expect(reloadedGroup.getByRole('button', { name: 'Loan EMIs' })).toHaveAttribute('aria-pressed', 'true');
  await expect(reloadedGroup.getByRole('button', { name: /Investments/ })).toHaveAttribute('aria-pressed', 'false');

  // Runway interactive card toggle between Essential (Needs) / Total spend and 3 / 6 / 9 / 12 target.
  const runwayCard = page.getByRole('region', { name: 'Emergency fund runway' });
  await expect(runwayCard).toBeVisible();
  await runwayCard.getByRole('group', { name: 'Expense basis for runway' }).getByRole('button', { name: 'Total spend' }).click();
  await expect(runwayCard.getByRole('button', { name: 'Total spend' })).toHaveAttribute('aria-pressed', 'true');
  await runwayCard.getByRole('group', { name: 'Target runway horizon' }).getByRole('button', { name: '12M' }).click();
  await expect(runwayCard.getByRole('button', { name: '12M' })).toHaveAttribute('aria-pressed', 'true');
  await expect(runwayCard).toContainText('Target: 12 mo');
  await runwayCard.getByRole('group', { name: 'Target runway horizon' }).getByRole('button', { name: '3M' }).click();
  await expect(runwayCard).toContainText('Target: 3 mo');

  // Switch to Debt & Prepayment tab and verify preset chips + sliders update savings.
  await page.getByRole('navigation', { name: 'Analytics sections' }).getByRole('button', { name: 'Debt & Prepayment' }).click();
  await expect(page).toHaveURL(/\/analytics\?tab=debt/);
  const sim = page.getByRole('region', { name: 'Loan prepayment simulator' });
  await expect(sim).toBeVisible();
  await sim.getByRole('button', { name: '+₹5,000/mo' }).click();
  await expect(sim.getByRole('button', { name: '+₹5,000/mo' })).toHaveAttribute('aria-pressed', 'true');
  await expect(sim.locator('.anl-area-saved')).toBeVisible();
  await sim.getByRole('button', { name: '1 extra EMI/yr' }).click();
  await expect(sim.getByRole('button', { name: '1 extra EMI/yr' })).toHaveAttribute('aria-pressed', 'true');
  await sim.getByRole('button', { name: 'Reset' }).click();

  // Verify desktop and mobile zero horizontal overflow.
  await page.goto('/analytics');
  await page.setViewportSize({ width: 1440, height: 900 });
  await assertNoHorizontalOverflow(page, 'desktop analytics');
  await page.setViewportSize({ width: 390, height: 844 });
  await assertNoHorizontalOverflow(page, 'mobile analytics');

  expect(consoleErrors).toEqual([]);
});
