import { readFileSync } from 'node:fs';
import {
  apiGetJson,
  apiPost,
  assertNoHorizontalOverflow,
  E2E_EMAIL,
  E2E_NAME,
  expect,
  formatInrSummary,
  test,
  uniqueSuffix,
} from './support';

interface IncomeRow {
  month: string;
  owner: string | null;
  take_home_paise: number;
}

interface CustomViewRow {
  id: number;
  name: string;
}

interface ExpenseCategoryRow {
  id: number;
  name: string;
  bucket: string;
  sort_order: number;
}

interface NetWorthResponse {
  net_worth_paise: number;
}

test('sidebar Household links open settings panels without a scope chip on settings', async ({
  page,
}) => {
  await page.goto('/settings');
  await expect(page.getByRole('heading', { name: 'Settings' })).toBeVisible();
  await expect(page.locator('.owner-scope-tag')).toHaveCount(0);
  await expect(page.locator('.scope-banner')).toHaveCount(0);

  const nav = page.locator('.sidebar').getByRole('navigation', { name: 'Main' });
  const household = nav.getByRole('group', { name: 'Household' });
  await household.getByRole('link', { name: 'Views', exact: true }).click();
  await expect(page).toHaveURL(/\/settings#views$/);
  await expect(page.locator('#views')).toBeVisible();
  await expect(household.getByRole('link', { name: 'Views', exact: true })).toHaveAttribute(
    'aria-current',
    'page',
  );
  await expect(household.getByRole('link', { name: 'Settings', exact: true })).not.toHaveAttribute(
    'aria-current',
    'page',
  );
  await expect(page.locator('.owner-scope-tag')).toHaveCount(0);

  await household.getByRole('link', { name: 'Members', exact: true }).click();
  await expect(page).toHaveURL(/\/settings#members$/);
  await expect(page.locator('#members')).toBeVisible();
  await expect(household.getByRole('link', { name: 'Members', exact: true })).toHaveAttribute(
    'aria-current',
    'page',
  );
  await expect(page.locator('.owner-scope-tag')).toHaveCount(0);

  await nav.getByRole('link', { name: 'Dashboard', exact: true }).click();
  await expect(page.getByRole('heading', { name: 'Dashboard' })).toBeVisible();
  await expect(page.locator('.owner-scope-tag')).toHaveText('Household-wide');
});

test('manage family members, custom views, income and metal override', async ({ page }) => {
  const suffix = uniqueSuffix();
  const ownerName = `Priya ${suffix}`;
  const viewName = `Family ${suffix}`;
  const cashName = `View Cash ${suffix}`;
  const unassignedName = `Household Only ${suffix}`;

  await page.goto('/settings');
  await expect(page.getByRole('heading', { name: 'Settings' })).toBeVisible();
  const nav = page.getByRole('navigation', { name: 'Settings sections' });
  await expect(nav.getByRole('heading', { name: 'Household', exact: true })).toBeVisible();
  await expect(nav.getByRole('heading', { name: 'Categories & data' })).toBeVisible();
  await expect(nav.getByRole('heading', { name: 'Account & security' })).toBeVisible();
  await expect(nav.getByRole('heading', { name: 'App & updates' })).toBeVisible();
  await expect(page.locator('.settings-nav-link')).toHaveCount(13);
  await assertNoHorizontalOverflow(page, 'desktop settings');
  const profile = page.locator('.settings-profile');
  await expect(profile).toContainText(E2E_NAME);
  await expect(profile).toContainText(E2E_EMAIL);
  await expect(profile).not.toContainText('Household ID');
  await expect(profile).not.toContainText('Signed in as');
  const profileDetails = page.locator('.settings-profile-details');
  await expect(profileDetails).toContainText('Access role');
  await expect(profileDetails).toContainText('Household ID');

  await expect(nav.getByRole('link', { name: 'Household details' })).toHaveAttribute(
    'aria-current',
    'page',
  );
  await expect(page.locator('#household')).toBeVisible();
  const householdValueLefts = await page
    .locator('#household .kv-row dd')
    .evaluateAll((elements) => elements.map((el) => Math.round(el.getBoundingClientRect().left)));
  expect(householdValueLefts.length).toBeGreaterThanOrEqual(4);
  for (const left of householdValueLefts) {
    expect(Math.abs(left - householdValueLefts[0])).toBeLessThanOrEqual(1);
  }
  await expect(profileDetails.locator('dd').nth(1)).not.toHaveClass(/\bnum\b/);

  await nav.getByRole('link', { name: 'Family members' }).click();
  await expect(page).toHaveURL(/\/settings#owners$/);
  const ownersSection = page.locator('#owners');
  await expect(ownersSection).toBeVisible();
  await page.locator('#owner-name').fill(ownerName);
  await ownersSection.getByRole('button', { name: 'Add family member' }).click();
  await expect(ownersSection.locator('.notice')).toContainText(`${ownerName} added.`);
  await expect(ownersSection).toContainText(ownerName);

  const ownedAssetResponse = await apiPost(page, '/api/v1/assets', {
    category: 'cash',
    name: cashName,
    invested_paise: 1_234_500,
    current_value_paise: 1_234_500,
    owner_allocations: { [ownerName]: 100 },
  });
  expect(ownedAssetResponse.ok(), await ownedAssetResponse.text()).toBeTruthy();
  const unassignedAssetResponse = await apiPost(page, '/api/v1/assets', {
    category: 'cash',
    name: unassignedName,
    invested_paise: 500_000,
    current_value_paise: 500_000,
  });
  expect(unassignedAssetResponse.ok(), await unassignedAssetResponse.text()).toBeTruthy();

  await nav.getByRole('link', { name: 'Custom views' }).click();
  await expect(page).toHaveURL(/\/settings#views$/);
  const viewsSection = page.locator('#views');
  await expect(viewsSection).toBeVisible();
  await page.locator('#view-name').fill(viewName);
  await viewsSection.getByLabel(E2E_NAME, { exact: true }).check();
  await viewsSection.getByLabel(ownerName, { exact: true }).check();
  await viewsSection.getByRole('button', { name: 'Add view' }).click();
  await expect(viewsSection.locator('.notice')).toContainText(`View "${viewName}" added.`);
  await expect(viewsSection).toContainText(viewName);
  await expect(viewsSection).toContainText(ownerName);

  const removeViewButton = viewsSection
    .locator('.row', { hasText: viewName })
    .getByRole('button', { name: 'Remove' });
  await removeViewButton.click();
  const removeViewHeading = page.getByRole('heading', { name: /^Remove view/ });
  await expect(removeViewHeading).toBeFocused();
  await page.keyboard.press('Escape');
  await expect(removeViewHeading).toHaveCount(0);
  await expect(removeViewButton).toBeFocused();

  const filter = page.getByLabel('Household view');
  await expect(filter.locator('option', { hasText: ownerName })).toHaveCount(1);
  await expect(filter.locator('option', { hasText: viewName })).toHaveCount(1);

  const ownedLink = page.getByRole('link', { name: cashName, exact: true });
  const unassignedLink = page.getByRole('link', { name: unassignedName, exact: true });

  // Member filter persists across reload and excludes an unassigned household asset.
  await filter.selectOption(ownerName);
  await page.goto('/assets');
  await expect(page.getByRole('heading', { name: 'Assets' })).toBeVisible();
  await expect(page.getByLabel('Household view')).toHaveValue(ownerName);
  await expect(ownedLink).toBeVisible();
  await expect(unassignedLink).toHaveCount(0);
  await page.reload();
  await expect(page.getByLabel('Household view')).toHaveValue(ownerName);
  await expect(ownedLink).toBeVisible();
  await expect(unassignedLink).toHaveCount(0);

  // Combined custom view includes the owned asset, excludes unassigned, and its Dashboard
  // net worth matches the scoped API response.
  const views = await apiGetJson<CustomViewRow[]>(page, '/api/v1/views');
  const view = views.find((item) => item.name === viewName);
  expect(view, `view ${viewName} should exist`).toBeTruthy();
  const viewId = view!.id;
  const viewNetWorth = await apiGetJson<NetWorthResponse>(
    page,
    `/api/v1/networth?view_id=${viewId}`,
  );
  await page.getByLabel('Household view').selectOption({ label: viewName });
  await expect(page.getByLabel('Household view')).toHaveValue(`view:${viewId}`);
  await expect(ownedLink).toBeVisible();
  await expect(unassignedLink).toHaveCount(0);

  await page.goto('/');
  await expect(page.getByRole('heading', { name: 'Dashboard' })).toBeVisible();
  await expect(page.locator('.dashboard-page')).toContainText(`${viewName} combined`);
  await expect(page.locator('.stat-card-networth .stat-card-value')).toHaveText(
    formatInrSummary(viewNetWorth.net_worth_paise),
  );

  // Switching back to Household shows both the owned and unassigned assets.
  await page.getByLabel('Household view').selectOption('__household');
  await expect(page.getByLabel('Household view')).toHaveValue('__household');
  await page.goto('/assets');
  await expect(ownedLink).toBeVisible();
  await expect(unassignedLink).toBeVisible();

  // Income is asserted via the specific owner fields + API, not a global household total
  // (retry-safe even if a previous attempt left another family member's income in the DB).
  await page.goto('/settings#income');
  const incomeSection = page.locator('#income');
  await expect(incomeSection).toBeVisible();
  const aaravIncome = page.getByLabel(`${E2E_NAME}: take-home (₹)`);
  const priyaIncome = page.getByLabel(`${ownerName}: take-home (₹)`);
  await expect(aaravIncome).toBeVisible();
  await expect(priyaIncome).toBeVisible();
  await aaravIncome.fill('85000');
  await priyaIncome.fill('12000');
  await expect(aaravIncome).toHaveValue('85000');
  await expect(priyaIncome).toHaveValue('12000');
  await expect(incomeSection).toContainText('Total monthly take-home:');
  await incomeSection.getByRole('button', { name: 'Save income' }).click();
  await expect(incomeSection.locator('.notice')).toContainText('Take-home income saved for');
  await expect(incomeSection.locator('.notice')).toContainText(E2E_NAME);
  await expect(incomeSection.locator('.notice')).toContainText(ownerName);

  const incomes = await apiGetJson<IncomeRow[]>(page, '/api/v1/income');
  const latestFor = (ownerNameToFind: string) =>
    incomes.find((row) => row.owner === ownerNameToFind);
  expect(latestFor(E2E_NAME)?.take_home_paise).toBe(8_500_000);
  expect(latestFor(ownerName)?.take_home_paise).toBe(1_200_000);

  await page.reload();
  await expect(page.getByLabel(`${E2E_NAME}: take-home (₹)`)).toHaveValue('85000');
  await expect(page.getByLabel(`${ownerName}: take-home (₹)`)).toHaveValue('12000');

  await nav.getByRole('link', { name: 'Metal rates' }).click();
  await expect(page).toHaveURL(/\/settings#metal-rates$/);
  const metalSection = page.locator('#metal-rates');
  await expect(metalSection).toBeVisible();
  await page.locator('#metal-gold24k_per_gram').fill('7100.50');
  await metalSection.getByRole('button', { name: 'Save metal rates' }).click();
  await expect(metalSection.locator('.notice')).toContainText(
    'Metal rates saved as a manual override.',
  );
  await expect(metalSection).toContainText('₹7,100.50');
  await expect(metalSection).toContainText('manual override');
});

test('desktop settings sub-nav reaches every section in one click and manages focus', async ({
  page,
}) => {
  const sections = [
    ['owners', 'Family members'],
    ['views', 'Custom views'],
    ['income', 'Monthly income'],
    ['expense-categories', 'Expense categories'],
    ['metal-rates', 'Metal rates'],
    ['import-export', 'Import & export'],
    ['household', 'Household details'],
    ['members', 'Members & access'],
    ['sessions', 'Sessions'],
    ['change-password', 'Change password'],
    ['agent', 'Agent access'],
    ['appearance', 'Appearance'],
    ['app-updates', 'App updates'],
  ] as const;

  await page.goto('/settings');
  await expect(page.getByRole('heading', { name: 'Settings' })).toBeVisible();
  const nav = page.getByRole('navigation', { name: 'Settings sections' });
  await expect(nav.getByRole('link')).toHaveCount(sections.length);
  await expect(nav.getByRole('link', { name: 'Household details' })).toHaveAttribute(
    'aria-current',
    'page',
  );

  for (const [id, label] of sections) {
    const link = nav.getByRole('link', { name: label, exact: true });
    await link.click();
    await expect(page).toHaveURL(new RegExp(`/settings#${id}$`));
    await expect(link).toHaveAttribute('aria-current', 'page');
    await expect(nav.locator('[aria-current="page"]')).toHaveCount(1);
    const section = page.locator(`#${id}`);
    await expect(section).toBeVisible();
    await expect(section.locator('h2').first()).toBeFocused();
  }

  const keyboardTarget = nav.getByRole('link', { name: 'Monthly income', exact: true });
  await keyboardTarget.focus();
  await page.keyboard.press('Enter');
  await expect(page).toHaveURL(/\/settings#income$/);
  await expect(keyboardTarget).toHaveAttribute('aria-current', 'page');
  await expect(page.locator('#income').locator('h2').first()).toBeFocused();

  await page.goto('/settings#sessions');
  await expect(page.locator('#sessions')).toBeVisible();
  await expect(page.locator('#household')).toHaveCount(0);
  await expect(nav.getByRole('link', { name: 'Sessions', exact: true })).toHaveAttribute(
    'aria-current',
    'page',
  );
});

test('CSV tools list every supported module and run export, template and import flows', async ({
  page,
}) => {
  const suffix = uniqueSuffix();
  const cardName = `CSV Card ${suffix}`;
  const cardSecret = `CardSecret#${suffix}`;
  const expenseLabel = `CSV Expense ${suffix}`;
  const importedLabel = `CSV Import ${suffix}`;

  const cardResponse = await apiPost(page, '/api/v1/credit-cards', {
    name: cardName,
    issuer: 'CSV Bank',
    last4: '4321',
    due_day: 12,
    statement_day: 3,
    statement_password: cardSecret,
  });
  expect(cardResponse.ok(), await cardResponse.text()).toBeTruthy();
  const card = (await cardResponse.json()) as { id: number };
  const categories = await apiGetJson<ExpenseCategoryRow[]>(
    page,
    '/api/v1/expense-categories',
  );
  const groceries = categories.find((category) => category.name === 'Groceries');
  expect(groceries).toBeTruthy();

  const expenseResponse = await apiPost(page, '/api/v1/expenses', {
    on: '2026-12-05',
    label: expenseLabel,
    amount_paise: 12_345,
    category_id: groceries!.id,
    payment_method: 'credit_card',
    credit_card_id: card.id,
    external_ref: `csv-e2e-${suffix}`,
  });
  expect(expenseResponse.ok(), await expenseResponse.text()).toBeTruthy();

  await page.goto('/settings#import-export');
  const section = page.locator('#import-export');
  await expect(section).toBeVisible();
  await section.getByRole('tab', { name: /CSV tools/ }).click();

  const exportOptions = await page.locator('#csv-export-module option').evaluateAll((options) =>
    options.map((option) => (option as HTMLOptionElement).value),
  );
  expect(exportOptions).toEqual([
    'assets',
    'valuations',
    'loans',
    'loan_payments',
    'insurance',
    'premiums',
    'income',
    'expenses',
    'credit_cards',
    'credit_card_bills',
    'business_transactions',
    'investment_transactions',
    'snapshots',
    'owners',
    'custom_views',
    'goals',
  ]);
  const importOptions = await page.locator('#csv-import-module option').evaluateAll((options) =>
    options.map((option) => (option as HTMLOptionElement).value),
  );
  expect(importOptions).toEqual([
    'assets',
    'valuations',
    'loans',
    'loan_payments',
    'insurance',
    'premiums',
    'income',
    'owners',
    'expenses',
    'credit_cards',
    'credit_card_bills',
    'goals',
    'business_transactions',
    'investment_transactions',
    'snapshots',
    'custom_views',
  ]);

  await page.locator('#csv-export-module').selectOption('expenses');
  const expenseDownloadPromise = page.waitForEvent('download');
  await section.getByRole('button', { name: 'Download CSV' }).click();
  const expenseDownload = await expenseDownloadPromise;
  expect(expenseDownload.suggestedFilename()).toBe('wealth-tracker-expenses.csv');
  const expenseCsv = readFileSync((await expenseDownload.path())!, 'utf8');
  expect(expenseCsv).toContain('category_name');
  expect(expenseCsv).toContain(expenseLabel);
  expect(expenseCsv).toContain(cardName);

  await page.locator('#csv-export-module').selectOption('credit_cards');
  const cardDownloadPromise = page.waitForEvent('download');
  await section.getByRole('button', { name: 'Download CSV' }).click();
  const cardDownload = await cardDownloadPromise;
  expect(cardDownload.suggestedFilename()).toBe('wealth-tracker-credit_cards.csv');
  const cardCsv = readFileSync((await cardDownload.path())!, 'utf8');
  expect(cardCsv).toContain(cardName);
  expect(cardCsv).not.toContain(cardSecret);
  expect(cardCsv).not.toContain('statement_password');

  await page.locator('#csv-import-module').selectOption('credit_card_bills');
  await expect(section).toContainText(
    'Required columns: card_name, billing_month (YYYY-MM), statement_amount_paise.',
  );
  const templateDownloadPromise = page.waitForEvent('download');
  await section.getByRole('button', { name: 'Download template' }).click();
  const templateDownload = await templateDownloadPromise;
  expect(templateDownload.suggestedFilename()).toBe(
    'wealth-tracker-credit_card_bills-template.csv',
  );
  const templateCsv = readFileSync((await templateDownload.path())!, 'utf8');
  expect(templateCsv).toContain('"card_name","billing_month"');

  await page.locator('#csv-import-module').selectOption('goals');
  await expect(section).toContainText('Required columns: name, target_amount_paise.');
  const goalsTemplatePromise = page.waitForEvent('download');
  await section.getByRole('button', { name: 'Download template' }).click();
  const goalsTemplate = await goalsTemplatePromise;
  expect(goalsTemplate.suggestedFilename()).toBe('wealth-tracker-goals-template.csv');
  expect(readFileSync((await goalsTemplate.path())!, 'utf8')).toContain(
    '"name","target_amount_paise","target_date","owner","status","notes","sort_order","links"',
  );

  await page.locator('#csv-import-module').selectOption('expenses');
  await expect(section).toContainText('Required columns: on, label, amount_paise.');
  const importCsv = [
    '"on","label","amount_paise","category","owner","payment_method","asset_name","credit_card_name","note","external_ref"',
    `"2026-12-06","${importedLabel}","2200","Groceries","","credit_card","","${cardName}","from csv","ui-${suffix}"`,
  ].join('\n');
  await page.locator('#csv-import-file').setInputFiles({
    name: 'expenses.csv',
    mimeType: 'text/csv',
    buffer: Buffer.from(`${importCsv}\n`),
  });
  await expect(page.locator('.csv-column-mapping')).toContainText('credit_card_name');
  await section.getByRole('button', { name: 'Preview CSV' }).click();
  await expect(section.locator('.csv-preview')).toContainText('Ready to import');
  await section.getByRole('button', { name: 'Import 1 row' }).click();
  await expect(section.locator('.notice')).toContainText('Imported 1 row(s) from CSV.');

  const imported = await apiGetJson<{
    items: { label: string; credit_card_id: number | null }[];
  }>(page, `/api/v1/expenses?q=${encodeURIComponent(importedLabel)}`);
  expect(imported.items).toHaveLength(1);
  expect(imported.items[0].label).toBe(importedLabel);
  expect(imported.items[0].credit_card_id).toBe(card.id);
});

test('default expense categories are shown in settings and can be reclassified', async ({
  page,
}) => {
  await page.goto('/settings#expense-categories');
  const section = page.locator('#expense-categories');
  await expect(section).toBeVisible();
  await expect(section.getByRole('heading', { name: 'Monthly budgets' })).toBeVisible();
  await expect(section.getByRole('heading', { name: 'Categories', exact: true })).toBeVisible();

  const defaults = [
    ['Housing', 'needs'],
    ['Groceries', 'needs'],
    ['Utilities', 'needs'],
    ['Transport', 'needs'],
    ['Health', 'needs'],
    ['Outside Food', 'wants'],
    ['Shopping', 'wants'],
    ['Entertainment', 'wants'],
    ['Investments', 'investment'],
  ] as const;
  for (const [name, bucket] of defaults) {
    await expect(section.locator('.exp-cat-name', { hasText: new RegExp(`^${name}$`) })).toBeVisible();
    await expect(section.getByLabel(`Bucket for ${name}`, { exact: true })).toHaveValue(bucket);
  }

  const categories = await apiGetJson<ExpenseCategoryRow[]>(
    page,
    '/api/v1/expense-categories',
  );
  for (const [name, bucket] of defaults) {
    expect(categories.find((category) => category.name === name)?.bucket).toBe(bucket);
  }
  expect(categories.some((category) => category.name === 'Loan')).toBe(false);

  const entertainment = section.getByLabel('Bucket for Entertainment');
  await entertainment.selectOption('needs');
  await expect(section.locator('.notice')).toContainText('Moved "Entertainment" to Needs.');
  await expect(entertainment).toHaveValue('needs');
  await entertainment.selectOption('wants');
  await expect(section.locator('.notice')).toContainText('Moved "Entertainment" to Wants.');
  await expect(entertainment).toHaveValue('wants');
});

test('appearance controls stay accessible under App & updates with >=40px targets on desktop and mobile', async ({
  page,
}) => {
  await page.setViewportSize({ width: 1440, height: 900 });
  await page.goto('/settings#appearance');
  const nav = page.getByRole('navigation', { name: 'Settings sections' });
  await expect(nav.getByRole('link', { name: 'Appearance', exact: true })).toHaveAttribute(
    'aria-current',
    'page',
  );
  await expect(page.locator('#appearance')).toBeVisible();
  await expect(page.getByRole('radiogroup', { name: 'Appearance' })).toHaveCount(1);
  for (const label of ['System', 'Light', 'Dark']) {
    const box = await page.getByRole('radio', { name: label }).boundingBox();
    expect(box?.height, `desktop ${label} button height`).toBeGreaterThanOrEqual(40);
  }
  await assertNoHorizontalOverflow(page, 'desktop settings appearance');

  await page.setViewportSize({ width: 390, height: 844 });
  await page.goto('/settings#appearance');
  await expect(page.locator('#settings-trigger-appearance')).toHaveAttribute(
    'aria-expanded',
    'true',
  );
  await expect(page.locator('#appearance')).toBeVisible();
  for (const label of ['System', 'Light', 'Dark']) {
    const box = await page.getByRole('radio', { name: label }).boundingBox();
    expect(box?.height, `mobile ${label} button height`).toBeGreaterThanOrEqual(40);
  }
  await assertNoHorizontalOverflow(page, 'mobile settings appearance');
});

test('scheduled cloud backup card renders under Import & export', async ({ page }) => {
  await page.goto('/settings#import-export');
  const card = page.locator('#cloud-backup');
  await expect(card).toBeVisible();
  await expect(card.getByRole('heading', { name: 'Scheduled cloud backup' })).toBeVisible();
  await expect(card.locator('.status-pill').getByText(/Off|Not configured|Healthy|Error|Never run/)).toBeVisible();
  const toggle = card.getByLabel('Enable scheduled cloud backup');
  if (await toggle.isVisible()) {
    if (!(await toggle.isChecked())) {
      await toggle.check();
    }
  }
  await expect(card.getByText(/Daily at \d{2}:\d{2} IST/)).toBeVisible();
  await expect(card.locator('.status-pill').getByText(/Not configured|Healthy|Error|Never run/)).toBeVisible();
});
