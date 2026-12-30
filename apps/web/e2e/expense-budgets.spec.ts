import {
  E2E_NAME,
  apiGetJson,
  apiPost,
  assertNoHorizontalOverflow,
  expect,
  test,
  uniqueSuffix,
} from './support';

interface ExpenseCategoryRow {
  id: number;
  name: string;
  bucket: string;
  monthly_budget_paise: number | null;
}

function kolkataToday(): string {
  return new Intl.DateTimeFormat('en-CA', { timeZone: 'Asia/Kolkata' }).format(new Date());
}

test('expense category actions manage rename, monthly budgets and guarded delete', async ({
  page,
}) => {
  const suffix = uniqueSuffix();
  const original = `Budget Cat ${suffix}`;
  const renamed = `Renamed Cat ${suffix}`;
  const emptyCat = `Delete Me ${suffix}`;
  const usedCat = `Used Cat ${suffix}`;

  await page.goto('/settings#expense-categories');
  const section = page.locator('#expense-categories');
  await expect(section).toBeVisible();
  await expect(section.getByRole('heading', { name: 'Monthly budgets' })).toBeVisible();
  await expect(section.getByRole('heading', { name: 'Categories', exact: true })).toBeVisible();
  await expect(section.getByText('No monthly budgets set yet.')).toBeVisible();
  await expect(section.getByLabel('New category monthly budget (₹)')).toHaveCount(0);

  // Create a category cleanly without a budget column.
  await section.getByLabel('New category name').fill(original);
  await section.getByLabel('New category bucket').selectOption('wants');
  await section.getByRole('button', { name: 'Add category' }).click();
  await expect(section.locator('.notice')).toContainText(
    `Category "${original}" added as Wants.`,
  );
  const row = section.locator('.exp-cat-row').filter({ hasText: original });
  await expect(row).toBeVisible();
  // Unbudgeted category row should NOT show budget clutter.
  await expect(row).not.toContainText('No monthly budget');
  await expect(row.getByRole('button', { name: /Set budget/i })).toHaveCount(0);
  await expect(section.locator('.exp-budget-setting-row').filter({ hasText: original })).toHaveCount(0);

  // Add a budget via the dedicated "+ Add budget" picker.
  const addBudgetBtn = section.getByRole('button', { name: '+ Add budget' });
  await addBudgetBtn.click();
  const addBudgetSelect = section.getByLabel('Budget category');
  await expect(addBudgetSelect).toBeFocused();
  await section.getByRole('button', { name: 'Cancel' }).click();
  await expect(addBudgetBtn).toBeFocused();

  await addBudgetBtn.click();
  const origCatOption = addBudgetSelect.locator('option', { hasText: `${original} (Wants)` });
  const origCatValue = await origCatOption.getAttribute('value');
  await addBudgetSelect.selectOption(origCatValue!);
  await section.getByLabel('Monthly budget (₹)').fill('1500');
  await section.getByRole('button', { name: 'Save budget' }).click();
  await expect(section.locator('.notice')).toContainText(
    `Set monthly budget for "${original}" to ₹1,500.`,
  );
  const budgetRow = section.locator('.exp-budget-setting-row').filter({ hasText: original });
  await expect(budgetRow).toContainText('Wants');
  await expect(budgetRow).toContainText('₹1,500');
  await expect(section.locator('.exp-budget-total')).toContainText('Total monthly budget: ₹1,500 across 1 category');

  // Opening and cancelling inline editors moves focus to the input and back to the trigger.
  const renameButton = row.getByRole('button', { name: `Rename ${original}` });
  await renameButton.click();
  const renameInput = row.getByLabel(`New name for ${original}`);
  await expect(renameInput).toBeFocused();
  await row.getByRole('button', { name: 'Cancel' }).click();
  await expect(renameButton).toBeFocused();
  await renameButton.click();
  await expect(renameInput).toBeFocused();

  // Rename validation: duplicate case-insensitive and empty names are rejected inline.
  await renameInput.fill('groceries');
  await row.getByRole('button', { name: 'Save name' }).click();
  await expect(row).toContainText('Expense category "groceries" already exists.');
  await renameInput.fill('   ');
  await row.getByRole('button', { name: 'Save name' }).click();
  await expect(row).toContainText('Category name is required.');
  await renameInput.fill(renamed);
  await row.getByRole('button', { name: 'Save name' }).click();
  await expect(section.locator('.notice')).toContainText(
    `Renamed "${original}" to "${renamed}".`,
  );
  await expect(row).toHaveCount(0);
  const renamedRow = section.locator('.exp-cat-row').filter({ hasText: renamed });
  await expect(renamedRow.locator('.exp-cat-name')).toHaveText(renamed);
  await expect(renamedRow.getByRole('button', { name: `Rename ${renamed}` })).toBeFocused();

  // Monthly budget: invalid input errors, valid edits save, blank clears.
  const renamedBudgetRow = section
    .locator('.exp-budget-setting-row')
    .filter({ hasText: renamed });
  const editBudgetButton = renamedBudgetRow.getByRole('button', {
    name: `Edit budget for ${renamed}`,
  });
  await editBudgetButton.click();
  const budgetInput = renamedBudgetRow.getByLabel(`Monthly budget (₹) for ${renamed}`);
  await expect(budgetInput).toBeFocused();
  await renamedBudgetRow.getByRole('button', { name: 'Cancel' }).click();
  await expect(editBudgetButton).toBeFocused();
  await editBudgetButton.click();
  await expect(budgetInput).toBeFocused();
  await budgetInput.fill('not-a-number');
  await renamedBudgetRow.getByRole('button', { name: 'Save budget' }).click();
  await expect(renamedBudgetRow).toContainText(
    'Enter a valid rupee amount, for example 5000.',
  );
  await budgetInput.fill('2500.50');
  await renamedBudgetRow.getByRole('button', { name: 'Save budget' }).click();
  await expect(section.locator('.notice')).toContainText(
    `Set monthly budget for "${renamed}" to ₹2,500.50.`,
  );
  await expect(renamedBudgetRow).toContainText('₹2,500.50');
  await expect(editBudgetButton).toBeFocused();

  // Blank input in edit clears budget and removes the row from Monthly budgets.
  await editBudgetButton.click();
  await expect(budgetInput).toBeFocused();
  await budgetInput.fill('');
  await renamedBudgetRow.getByRole('button', { name: 'Save budget' }).click();
  await expect(section.locator('.notice')).toContainText(
    `Cleared monthly budget for "${renamed}".`,
  );
  await expect(section.locator('.notice')).toBeFocused();
  await expect(renamedBudgetRow).toHaveCount(0);
  await expect(section.getByText('No monthly budgets set yet.')).toBeVisible();

  // Re-add via picker and clear using the Remove button.
  await section.getByRole('button', { name: '+ Add budget' }).click();
  const reAddSelect = section.getByLabel('Budget category');
  const renamedOptionValue = await reAddSelect
    .locator('option', { hasText: `${renamed} (Wants)` })
    .getAttribute('value');
  await reAddSelect.selectOption(renamedOptionValue!);
  await section.getByLabel('Monthly budget (₹)').fill('800');
  await section.getByRole('button', { name: 'Save budget' }).click();
  await expect(renamedBudgetRow).toContainText('₹800');
  await renamedBudgetRow.getByRole('button', { name: `Remove budget for ${renamed}` }).click();
  await expect(section.locator('.notice')).toContainText(
    `Cleared monthly budget for "${renamed}".`,
  );
  await expect(section.locator('.notice')).toBeFocused();
  await expect(renamedBudgetRow).toHaveCount(0);

  // Unused category delete uses ConfirmPanel focus handling and removes the row.
  await section.getByLabel('New category name').fill(emptyCat);
  await section.getByLabel('New category bucket').selectOption('needs');
  await section.getByRole('button', { name: 'Add category' }).click();
  await expect(section.locator('.notice')).toContainText(
    `Category "${emptyCat}" added as Needs.`,
  );
  const emptyRow = section.locator('.exp-cat-row').filter({ hasText: emptyCat });
  const deleteButton = emptyRow.getByRole('button', { name: `Delete ${emptyCat}` });
  await deleteButton.click();
  const confirmHeading = page.getByRole('heading', {
    name: `Delete expense category “${emptyCat}”?`,
  });
  await expect(confirmHeading).toBeVisible();
  await expect(confirmHeading).toBeFocused();
  await page.keyboard.press('Escape');
  await expect(confirmHeading).toHaveCount(0);
  await expect(deleteButton).toBeFocused();
  await deleteButton.click();
  await emptyRow.getByRole('button', { name: 'Delete category' }).click();
  await expect(section.locator('.notice')).toContainText(`Deleted category "${emptyCat}".`);
  await expect(section.locator('.notice')).toBeFocused();
  await expect(emptyRow).toHaveCount(0);

  // Categories still referenced by expenses cannot be deleted.
  await section.getByLabel('New category name').fill(usedCat);
  await section.getByLabel('New category bucket').selectOption('needs');
  await section.getByRole('button', { name: 'Add category' }).click();
  await expect(section.locator('.notice')).toContainText(
    `Category "${usedCat}" added as Needs.`,
  );
  const categories = await apiGetJson<ExpenseCategoryRow[]>(
    page,
    '/api/v1/expense-categories',
  );
  const usedCategory = categories.find((category) => category.name === usedCat);
  expect(usedCategory).toBeTruthy();
  const expenseResponse = await apiPost(page, '/api/v1/expenses', {
    on: kolkataToday(),
    label: `Used category expense ${suffix}`,
    amount_paise: 12_500,
    category_id: usedCategory!.id,
  });
  expect(expenseResponse.ok(), await expenseResponse.text()).toBeTruthy();
  const usedRow = section.locator('.exp-cat-row').filter({ hasText: usedCat });
  await usedRow.getByRole('button', { name: `Delete ${usedCat}` }).click();
  const confirmPanel = usedRow.locator('.exp-cat-confirm');
  await confirmPanel.getByRole('button', { name: 'Delete category' }).click();
  await expect(confirmPanel.getByRole('alert')).toContainText('used by 1 expense');
  await expect(usedRow).toBeVisible();
  await confirmPanel.getByRole('button', { name: 'Cancel' }).click();
  await expect(usedRow).toBeVisible();
});

test('category budgets show progress, over-budget state and all-time explanation', async ({
  page,
}) => {
  const suffix = uniqueSuffix();
  const overName = `Over Budget ${suffix}`;
  const zeroName = `Zero Spend ${suffix}`;
  const today = kolkataToday();

  const overCategory = await apiPost(page, '/api/v1/expense-categories', {
    name: overName,
    bucket: 'wants',
    monthly_budget_paise: 100_000,
  });
  expect(overCategory.ok(), await overCategory.text()).toBeTruthy();
  const overCategoryBody = (await overCategory.json()) as { id: number };
  const zeroCategory = await apiPost(page, '/api/v1/expense-categories', {
    name: zeroName,
    bucket: 'needs',
    monthly_budget_paise: 50_000,
  });
  expect(zeroCategory.ok(), await zeroCategory.text()).toBeTruthy();
  const excludedName = `Excluded Budget ${suffix}`;
  const excludedCategory = await apiPost(page, '/api/v1/expense-categories', {
    name: excludedName,
    bucket: 'investment',
    monthly_budget_paise: 100_000,
  });
  expect(excludedCategory.ok(), await excludedCategory.text()).toBeTruthy();
  const excludedCategoryBody = (await excludedCategory.json()) as { id: number };
  const excludedExpense = await apiPost(page, '/api/v1/expenses', {
    on: today,
    label: `Excluded budget spend ${suffix}`,
    amount_paise: 30_000,
    category_id: excludedCategoryBody.id,
  });
  expect(excludedExpense.ok(), await excludedExpense.text()).toBeTruthy();

  const expenseResponse = await apiPost(page, '/api/v1/expenses', {
    on: today,
    label: `Over budget spend ${suffix}`,
    amount_paise: 120_000,
    category_id: overCategoryBody.id,
  });
  expect(expenseResponse.ok(), await expenseResponse.text()).toBeTruthy();
  const uncategorizedResponse = await apiPost(page, '/api/v1/expenses', {
    on: today,
    label: `Uncategorized budget test ${suffix}`,
    amount_paise: 7_000,
  });
  expect(uncategorizedResponse.ok(), await uncategorizedResponse.text()).toBeTruthy();

  for (const viewport of [
    { name: 'desktop', width: 1440, height: 1000 },
    { name: 'mobile', width: 390, height: 844 },
  ]) {
    await page.setViewportSize({ width: viewport.width, height: viewport.height });
    await page.goto('/expenses');
    await page
      .getByRole('group', { name: 'Expense sections' })
      .getByRole('button', { name: 'Reports' })
      .click();
    await expect(page.getByRole('heading', { name: 'Category budgets' })).toBeVisible();
    const panel = page.locator('.exp-budget-panel');
    await expect(panel.getByRole('link', { name: /budgets/i })).toHaveCount(0);
    await expect(page.getByRole('link', { name: 'Manage categories' })).toHaveAttribute(
      'href',
      '/settings#expense-categories',
    );

    const overRow = panel.locator('.exp-budget-row').filter({ hasText: overName });
    await expect(overRow).toBeVisible();
    await expect(overRow).toContainText('₹1,200 of ₹1,000');
    await expect(overRow).toContainText('120% used');
    await expect(overRow).toContainText('Over by ₹200');
    const overBar = overRow.getByRole('progressbar', { name: `${overName} budget progress` });
    await expect(overBar).toHaveAttribute('aria-valuenow', '100');
    await expect(overBar).toHaveAttribute(
      'aria-valuetext',
      '₹1,200 of ₹1,000 spent, 120% used, over by ₹200',
    );

    const zeroRow = panel.locator('.exp-budget-row').filter({ hasText: zeroName });
    await expect(zeroRow).toBeVisible();
    await expect(zeroRow).toContainText('₹0 of ₹500');
    await expect(zeroRow).toContainText('0% used');
    await expect(zeroRow).toContainText('₹500 remaining');
    const zeroBar = zeroRow.getByRole('progressbar', { name: `${zeroName} budget progress` });
    await expect(zeroBar).toHaveAttribute('aria-valuenow', '0');
    await expect(panel).toContainText('spent outside budgeted categories');
    await expect(panel).toContainText('uncategorized');
    await expect(panel).not.toContainText(excludedName);
    await expect(panel).toContainText(
      'Budgets saved on excluded categories are not tracked',
    );
    await assertNoHorizontalOverflow(page, `${viewport.name} category budgets`);

    await page.getByRole('button', { name: 'All time' }).click();
    await expect(panel).toContainText('Category budgets are monthly');
    await expect(panel.getByRole('progressbar')).toHaveCount(0);
    await assertNoHorizontalOverflow(page, `${viewport.name} all-time category budgets`);
  }
});

test('expense category actions stay usable at 390px without horizontal overflow', async ({
  page,
}) => {
  await page.setViewportSize({ width: 390, height: 844 });
  const name = `Mobile Cat ${uniqueSuffix()}`;
  await page.goto('/settings#expense-categories');
  const section = page.locator('#expense-categories');
  await expect(section).toBeVisible();

  await section.getByLabel('New category name').fill(name);
  await section.getByRole('button', { name: 'Add category' }).click();
  await expect(section.locator('.notice')).toContainText(`Category "${name}" added as Needs.`);
  const row = section.locator('.exp-cat-row').filter({ hasText: name });
  await expect(row).toBeVisible();
  await assertNoHorizontalOverflow(page, 'mobile expense categories');

  const addBudgetBtn = section.getByRole('button', { name: '+ Add budget' });
  await addBudgetBtn.click();
  const addBudgetSelect = section.getByLabel('Budget category');
  const optionVal = await addBudgetSelect
    .locator('option', { hasText: `${name} (Needs)` })
    .getAttribute('value');
  await addBudgetSelect.selectOption(optionVal!);
  await section.getByLabel('Monthly budget (₹)').fill('900');
  await assertNoHorizontalOverflow(page, 'mobile add budget form');
  await section.getByRole('button', { name: 'Save budget' }).click();
  const budgetRow = section.locator('.exp-budget-setting-row').filter({ hasText: name });
  await expect(budgetRow).toBeVisible();
  await assertNoHorizontalOverflow(page, 'mobile budgeted row');

  await budgetRow.getByRole('button', { name: `Edit budget for ${name}` }).click();
  await expect(budgetRow.getByLabel(`Monthly budget (₹) for ${name}`)).toBeVisible();
  await assertNoHorizontalOverflow(page, 'mobile category budget form');
  await budgetRow.getByRole('button', { name: 'Cancel' }).click();

  await row.getByRole('button', { name: `Rename ${name}` }).click();
  await expect(row.getByLabel(`New name for ${name}`)).toBeVisible();
  await assertNoHorizontalOverflow(page, 'mobile rename category form');
  await row.getByRole('button', { name: 'Cancel' }).click();

  await row.getByRole('button', { name: `Delete ${name}` }).click();
  const confirmPanel = row.locator('.exp-cat-confirm');
  await expect(confirmPanel.getByRole('heading', { name: /^Delete expense category/ })).toBeVisible();
  await assertNoHorizontalOverflow(page, 'mobile category delete confirm');
  await confirmPanel.getByRole('button', { name: 'Cancel' }).click();

  await row.getByRole('button', { name: `Delete ${name}` }).click();
  await row.getByRole('button', { name: 'Delete category' }).click();
  await expect(section.locator('.notice')).toContainText(`Deleted category "${name}".`);
  await expect(row).toHaveCount(0);
});

test('excluded bucket budgets are marked ignored and preserved or cleared explicitly', async ({
  page,
}) => {
  const suffix = uniqueSuffix();
  const excludedName = `Excluded Budget ${suffix}`;
  const preservedName = `Preserved Budget ${suffix}`;
  const excludedCategory = await apiPost(page, '/api/v1/expense-categories', {
    name: excludedName,
    bucket: 'investment',
    monthly_budget_paise: 100_000,
  });
  expect(excludedCategory.ok(), await excludedCategory.text()).toBeTruthy();
  const preservedCategory = await apiPost(page, '/api/v1/expense-categories', {
    name: preservedName,
    bucket: 'needs',
    monthly_budget_paise: 50_000,
  });
  expect(preservedCategory.ok(), await preservedCategory.text()).toBeTruthy();

  await page.goto('/settings#expense-categories');
  const section = page.locator('#expense-categories');
  await expect(section).toBeVisible();

  // Excluded-bucket categories are NOT offered in the "+ Add budget" picker.
  await section.getByRole('button', { name: '+ Add budget' }).click();
  const pickerSelect = section.getByLabel('Budget category');
  await expect(pickerSelect.locator('option', { hasText: excludedName })).toHaveCount(0);
  await expect(pickerSelect.locator('option', { hasText: preservedName })).toHaveCount(0);
  await section.getByRole('button', { name: 'Cancel' }).click();

  // Stale excluded-bucket budgets still surface in Monthly budgets so they can be cleared.
  const excludedBudgetRow = section
    .locator('.exp-budget-setting-row')
    .filter({ hasText: excludedName });
  await expect(excludedBudgetRow).toContainText(
    'Saved budget ₹1,000 is ignored for Investment categories; budgets apply to Needs and Wants only.',
  );
  await expect(
    excludedBudgetRow.getByRole('button', { name: `Edit budget for ${excludedName}` }),
  ).toHaveCount(0);

  // Reclassifying a budgeted category preserves its stored budget and marks it ignored in Monthly budgets.
  const preservedRow = section.locator('.exp-cat-row').filter({ hasText: preservedName });
  await preservedRow.getByLabel(`Bucket for ${preservedName}`).selectOption('excluded');
  await expect(section.locator('.notice')).toContainText(
    `Moved "${preservedName}" to Excluded.`,
  );
  const preservedBudgetRow = section
    .locator('.exp-budget-setting-row')
    .filter({ hasText: preservedName });
  await expect(preservedBudgetRow).toContainText(
    'Saved budget ₹500 is ignored for Excluded categories; budgets apply to Needs and Wants only.',
  );
  let categories = await apiGetJson<ExpenseCategoryRow[]>(
    page,
    '/api/v1/expense-categories',
  );
  expect(categories.find((row) => row.name === preservedName)?.monthly_budget_paise).toBe(
    50_000,
  );

  const clearSavedBudget = excludedBudgetRow.getByRole('button', {
    name: `Clear saved budget for ${excludedName}`,
  });
  let failClear = true;
  await page.route('**/api/v1/expense-categories/*', async (route) => {
    if (route.request().method() === 'PATCH' && failClear) {
      await route.fulfill({
        status: 400,
        contentType: 'application/json',
        body: JSON.stringify({ detail: 'Could not clear saved budget' }),
      });
      return;
    }
    await route.continue();
  });
  await clearSavedBudget.click();
  await expect(excludedBudgetRow.getByRole('alert')).toContainText(
    'Could not clear saved budget',
  );
  await expect(excludedBudgetRow).toContainText(
    'Saved budget ₹1,000 is ignored for Investment categories; budgets apply to Needs and Wants only.',
  );
  await expect(clearSavedBudget).toBeVisible();

  failClear = false;
  await clearSavedBudget.click();
  await expect(section.locator('.notice')).toContainText(
    `Cleared monthly budget for "${excludedName}".`,
  );
  await expect(section.locator('.notice')).toBeFocused();
  await expect(excludedBudgetRow).toHaveCount(0);
  await page.unroute('**/api/v1/expense-categories/*');
  categories = await apiGetJson<ExpenseCategoryRow[]>(
    page,
    '/api/v1/expense-categories',
  );
  expect(categories.find((row) => row.name === excludedName)?.monthly_budget_paise).toBeNull();
});

test('category budgets show loading, error retry and empty states', async ({ page }) => {
  let releaseCategories!: () => void;
  const categoryGate = new Promise<void>((resolve) => {
    releaseCategories = resolve;
  });
  let categoryCalls = 0;
  await page.route('**/api/v1/expense-categories', async (route) => {
    categoryCalls += 1;
    if (categoryCalls === 1) {
      await categoryGate;
      await route.fulfill({
        status: 400,
        contentType: 'application/json',
        body: JSON.stringify({ detail: 'Categories unavailable' }),
      });
      return;
    }
    await route.continue();
  });

  await page.goto('/expenses');
  await page
    .getByRole('group', { name: 'Expense sections' })
    .getByRole('button', { name: 'Reports' })
    .click();
  const panel = page.locator('.exp-budget-panel');
  await expect(panel.getByText('Loading category budgets…')).toBeVisible();
  releaseCategories();
  await expect(panel.getByText('Categories unavailable')).toBeVisible();
  await panel.getByRole('button', { name: 'Try again' }).click();
  await expect(panel.getByText('Categories unavailable')).toHaveCount(0);
  await expect(panel.getByRole('button', { name: 'Try again' })).toHaveCount(0);
  await page.unroute('**/api/v1/expense-categories');

  await page.route('**/api/v1/expense-categories', (route) =>
    route.fulfill({
      status: 200,
      contentType: 'application/json',
      body: '[]',
    }),
  );
  await page.goto('/expenses');
  await page
    .getByRole('group', { name: 'Expense sections' })
    .getByRole('button', { name: 'Reports' })
    .click();
  await expect(panel.getByText('No category budgets set')).toBeVisible();
  await expect(panel.getByRole('link', { name: 'Set category budgets' })).toHaveAttribute(
    'href',
    '/settings#expense-categories',
  );
  await page.unroute('**/api/v1/expense-categories');
});

test('category budgets explain owner and custom view spending scope', async ({ page }) => {
  const suffix = uniqueSuffix();
  const ownerName = `Scope Owner ${suffix}`;
  const viewName = `Scope View ${suffix}`;
  const categoryName = `Scope Budget ${suffix}`;
  const ownerResponse = await apiPost(page, '/api/v1/owners', { name: ownerName });
  expect(ownerResponse.ok(), await ownerResponse.text()).toBeTruthy();
  const viewResponse = await apiPost(page, '/api/v1/views', {
    name: viewName,
    members: [ownerName, E2E_NAME],
  });
  expect(viewResponse.ok(), await viewResponse.text()).toBeTruthy();
  const view = (await viewResponse.json()) as { id: number };
  const categoryResponse = await apiPost(page, '/api/v1/expense-categories', {
    name: categoryName,
    bucket: 'needs',
    monthly_budget_paise: 50_000,
  });
  expect(categoryResponse.ok(), await categoryResponse.text()).toBeTruthy();

  await page.goto('/expenses');
  await page
    .getByRole('group', { name: 'Expense sections' })
    .getByRole('button', { name: 'Reports' })
    .click();
  const panel = page.locator('.exp-budget-panel');
  await expect(panel).toContainText(categoryName);
  const scopeSelect = page.getByLabel('Household view');
  await scopeSelect.selectOption(ownerName);
  await expect(panel).toContainText(
    'Spending follows the selected owner or view. Budgets remain household category targets.',
  );
  await scopeSelect.selectOption(`view:${view.id}`);
  await expect(panel).toContainText(
    'Spending follows the selected owner or view. Budgets remain household category targets.',
  );
  await scopeSelect.selectOption('__household');
  await expect(panel).not.toContainText('Spending follows the selected owner or view.');
});


test('newly created categories append after defaults in settings and the expense picker', async ({
  page,
}) => {
  const name = `Appended Category ${uniqueSuffix()}`;
  await page.goto('/settings#expense-categories');
  const section = page.locator('#expense-categories');
  await expect(section).toBeVisible();
  await section.getByLabel('New category name').fill(name);
  await section.getByLabel('New category bucket').selectOption('wants');
  await section.getByRole('button', { name: 'Add category' }).click();
  await expect(section.locator('.notice')).toContainText(
    `Category "${name}" added as Wants.`,
  );

  const settingsNames = await section
    .locator('.exp-cat-row .exp-cat-name')
    .allTextContents();
  expect(settingsNames.at(-1)).toBe(name);
  expect(settingsNames.indexOf('Investments')).toBeLessThan(
    settingsNames.indexOf(name),
  );

  await page.goto('/expenses');
  await page.locator('.exp-head-add').click();
  const dialog = page.getByRole('dialog', { name: 'Add expense' });
  await expect(dialog).toBeVisible();
  await dialog.locator('#exp-category').click();
  const options = await dialog.locator('.exp-cat-picker-option').allTextContents();
  const newIndex = options.findIndex((option) => option.includes(name));
  expect(newIndex).toBeGreaterThan(-1);
  expect(options.findIndex((option) => option.includes('Housing'))).toBeLessThan(newIndex);
  expect(options.findIndex((option) => option.includes('Investments'))).toBeLessThan(
    newIndex,
  );
});
