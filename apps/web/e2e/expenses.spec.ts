import {
  apiGetJson,
  apiPost,
  assertNoHorizontalOverflow,
  E2E_NAME,
  expect,
  test,
  uniqueSuffix,
} from './support';

interface CategoryRow {
  id: number;
  name: string;
  bucket: string;
}

interface ExpenseRow {
  id: number;
  on: string;
  label: string;
  amount_paise: number;
  category_id: number | null;
}

async function browserToday(page: import('@playwright/test').Page): Promise<string> {
  return page.evaluate(() => {
    const parts = new Intl.DateTimeFormat('en-CA', {
      timeZone: 'Asia/Kolkata',
      year: 'numeric',
      month: '2-digit',
      day: '2-digit',
    }).formatToParts(new Date());
    const value = (type: string) => parts.find((part) => part.type === type)?.value ?? '';
    return `${value('year')}-${value('month')}-${value('day')}`;
  });
}

async function ensureCategory(
  page: import('@playwright/test').Page,
  name: string,
  bucket: 'needs' | 'wants' = 'needs',
): Promise<CategoryRow> {
  const existing = await apiGetJson<CategoryRow[]>(page, '/api/v1/expense-categories');
  const found = existing.find((cat) => cat.name.toLowerCase() === name.toLowerCase());
  if (found) return found;
  const response = await apiPost(page, '/api/v1/expense-categories', {
    name,
    bucket,
  });
  expect(response.ok(), await response.text()).toBeTruthy();
  return (await response.json()) as CategoryRow;
}

async function openAddExpenseDialog(page: import('@playwright/test').Page) {
  const viewport = page.viewportSize();
  const isMobile = Boolean(viewport && viewport.width <= 768);
  const addButton = isMobile
    ? page.locator('.exp-fab')
    : page.locator('.exp-head-add');
  await addButton.click();
  const dialog = page.getByRole('dialog', { name: 'Add expense' });
  await expect(dialog).toBeVisible();
  return dialog;
}

for (const viewport of [
  { name: 'desktop', width: 1440, height: 1000 },
  { name: 'mobile', width: 390, height: 844 },
]) {
  test(`auto-selects category from label, respects manual override, and preserves edited expense category on ${viewport.name}`, async ({
    page,
  }) => {
    await page.setViewportSize({ width: viewport.width, height: viewport.height });
    const suffix = uniqueSuffix();
    const today = await browserToday(page);
    const groceriesCat = await ensureCategory(page, 'Groceries', 'needs');
    const healthCat = await ensureCategory(page, 'Health', 'needs');
    const manualLabel = `ClinicVisit${suffix}`;

    // Seed an existing expense with a non-matching label assigned to Health.
    const createResponse = await apiPost(page, '/api/v1/expenses', {
      on: today,
      label: manualLabel,
      amount_paise: 45000,
      category_id: healthCat.id,
      owner: E2E_NAME,
      payment_method: 'upi',
    });
    expect(createResponse.ok(), await createResponse.text()).toBeTruthy();
    const seeded = (await createResponse.json()) as ExpenseRow;

    await page.goto('/expenses');
    await expect(page.getByRole('heading', { name: 'Spending calendar' })).toBeVisible();

    // 1. Add expense: typing matching label auto-selects category and shows hint.
    const dialog = await openAddExpenseDialog(page);
    const labelInput = dialog.locator('#exp-label');
    const categoryInput = dialog.locator('#exp-category');
    await labelInput.fill('groceries');
    await expect(categoryInput).toHaveValue(`${groceriesCat.name} (Needs)`);
    await expect(dialog.getByText('Auto-selected from label')).toBeVisible();

    // 2. Manual selection stops subsequent auto-overrides.
    await categoryInput.fill('');
    await categoryInput.click();
    await dialog.getByRole('option', { name: new RegExp(`^${healthCat.name}\\b`, 'i') }).click();
    await expect(categoryInput).toHaveValue(`${healthCat.name} (Needs)`);
    await expect(dialog.getByText('Auto-selected from label')).toHaveCount(0);

    await labelInput.fill('Groceries');
    await expect(categoryInput).toHaveValue(`${healthCat.name} (Needs)`);
    await expect(dialog.getByText('Auto-selected from label')).toHaveCount(0);

    await dialog.getByRole('button', { name: 'Cancel' }).click();
    await expect(dialog).toBeHidden();

    // 3. Editing an existing expense does not overwrite its category.
    const isMobile = viewport.width <= 768;
    if (isMobile) {
      const trayToggle = page.locator('.exp-tray-toggle');
      if ((await trayToggle.getAttribute('aria-expanded')) !== 'true') {
        await trayToggle.click();
      }
    }
    await page.getByRole('button', { name: `Edit ${manualLabel}` }).click();
    const editDialog = page.getByRole('dialog', { name: 'Edit expense' });
    await expect(editDialog).toBeVisible();
    await expect(editDialog.locator('#exp-category')).toHaveValue(`${healthCat.name} (Needs)`);
    await editDialog.locator('#exp-label').fill('groceries');
    await expect(editDialog.locator('#exp-category')).toHaveValue(`${healthCat.name} (Needs)`);
    await expect(editDialog.getByText('Auto-selected from label')).toHaveCount(0);
    await editDialog.getByRole('button', { name: 'Cancel' }).click();
    await expect(editDialog).toBeHidden();

    expect(seeded.category_id).toBe(healthCat.id);
    await assertNoHorizontalOverflow(page, `expenses auto-categorize ${viewport.name}`);
  });
}

test('mobile expenses calendar shows short month label, keeps FAB clear of day cells, and clears days 28-31 on scroll', async ({
  page,
}) => {
  await page.setViewportSize({ width: 390, height: 844 });
  await page.goto('/expenses');
  await expect(page.getByRole('heading', { name: 'Spending calendar' })).toBeVisible();

  // Short month label is visible and not ellipsized/clipped.
  const shortMonth = page.locator('.exp-calendar-toolbar .exp-month-label-short');
  await expect(shortMonth).toBeVisible();
  await expect(shortMonth).toHaveText(/^[A-Z][a-z]{2} \d{4}$/);
  const labelClipped = await page
    .locator('.exp-calendar-toolbar .exp-month-label')
    .evaluate((el) => el.scrollWidth > el.clientWidth + 1);
  expect(labelClipped).toBe(false);

  // FAB stays inside the day tray header and does not overlap any calendar cell.
  const fabBox = await page.locator('.exp-fab').boundingBox();
  const trayBox = await page.locator('.exp-day-panel').boundingBox();
  expect(fabBox).toBeTruthy();
  expect(trayBox).toBeTruthy();
  expect(fabBox!.y).toBeGreaterThanOrEqual(trayBox!.y - 1);

  // Scrolling to bottom clears days 28-31 above the fixed day tray + bottom nav.
  await page.evaluate(() => window.scrollTo(0, document.documentElement.scrollHeight));
  const trayAfterScroll = await page.locator('.exp-day-panel').boundingBox();
  const bottomRowBoxes = await page
    .locator('.exp-calendar-grid button[data-date]:not(.is-outside)')
    .evaluateAll((buttons) =>
      buttons
        .filter((btn) => {
          const day = Number(btn.getAttribute('data-date')?.slice(8, 10) ?? '0');
          return day >= 27;
        })
        .map((btn) => {
          const r = btn.getBoundingClientRect();
          return { date: btn.getAttribute('data-date'), bottom: r.bottom, top: r.top, left: r.left, right: r.right };
        }),
    );
  expect(bottomRowBoxes.length).toBeGreaterThan(0);
  for (const box of bottomRowBoxes) {
    expect(box.bottom, `day ${box.date} should clear fixed tray`).toBeLessThanOrEqual(
      trayAfterScroll!.y + 1,
    );
  }

  await assertNoHorizontalOverflow(page, 'mobile calendar ux-04');
});
