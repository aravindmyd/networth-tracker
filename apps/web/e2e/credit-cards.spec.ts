import type { Page } from '@playwright/test';
import {
  BASE_URL,
  E2E_NAME,
  apiGetJson,
  assertNoHorizontalOverflow,
  expect,
  formatInr,
  getCsrfToken,
  test,
  uniqueSuffix,
} from './support';

interface CardRow {
  id: number;
  name: string;
  status: string;
  closed_on: string | null;
}

interface WaiverCardRow extends CardRow {
  annual_fee_paise: number;
  fee_waiver_spend_paise: number | null;
  fee_renewal_month: number | null;
}

interface ExpenseRow {
  id: number;
  label: string;
  amount_paise: number;
  credit_card_id: number | null;
}

async function apiJson<T>(
  page: Page,
  method: 'POST' | 'PUT' | 'PATCH',
  pathName: string,
  data?: unknown,
): Promise<T> {
  const csrf = await getCsrfToken(page);
  const response = await page.request.fetch(`${BASE_URL}${pathName}`, {
    method,
    headers: { 'X-CSRF-Token': csrf },
    data: data ?? undefined,
  });
  if (!response.ok()) {
    throw new Error(
      `${method} ${pathName} failed: ${response.status()} ${await response.text()}`,
    );
  }
  return (await response.json()) as T;
}

async function browserToday(page: Page): Promise<string> {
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

function addDaysIso(iso: string, days: number): string {
  const [year, month, day] = iso.split('-').map(Number);
  const date = new Date(Date.UTC(year, month - 1, day + days));
  return date.toISOString().slice(0, 10);
}

function shiftMonthKey(monthKey: string, delta: number): string {
  const [year, month] = monthKey.split('-').map(Number);
  const date = new Date(Date.UTC(year, month - 1 + delta, 1));
  return `${date.getUTCFullYear()}-${String(date.getUTCMonth() + 1).padStart(2, '0')}`;
}

function shortDate(iso: string): string {
  const [year, month, day] = iso.split('-').map(Number);
  const months = ['Jan', 'Feb', 'Mar', 'Apr', 'May', 'Jun', 'Jul', 'Aug', 'Sep', 'Oct', 'Nov', 'Dec'];
  return `${day} ${months[month - 1]} ${year}`;
}

async function createCard(
  page: Page,
  payload: Record<string, unknown>,
): Promise<CardRow> {
  return apiJson<CardRow>(page, 'POST', '/api/v1/credit-cards', payload);
}

async function upsertBill(
  page: Page,
  cardId: number,
  billingMonth: string,
  body: Record<string, unknown>,
): Promise<void> {
  await apiJson(
    page,
    'PUT',
    `/api/v1/credit-cards/${cardId}/bills/${billingMonth}`,
    body,
  );
}

test('bills and cards sort accessibly with urgent due dates, stats sheet and no overflow', async ({
  page,
}) => {
  await page.goto('/credit-cards');
  await expect(page.getByRole('heading', { name: 'Credit cards' })).toBeVisible();
  const today = await browserToday(page);
  const billingMonth = today.slice(0, 7);
  const previousMonth = shiftMonthKey(billingMonth, -1);
  const suffix = uniqueSuffix();
  const prefix = `CC ${suffix}`;

  const alpha = await createCard(page, {
    name: `${prefix} Alpha`,
    issuer: 'Example Bank',
    due_day: 10,
    statement_day: 20,
    credit_limit_paise: 10_000_000,
  });
  const bravo = await createCard(page, {
    name: `${prefix} Bravo`,
    issuer: 'Example Bank',
    due_day: 4,
    statement_day: 10,
  });
  const charlie = await createCard(page, {
    name: `${prefix} Charlie`,
    issuer: 'Example Bank',
    due_day: 6,
    statement_day: 25,
  });
  const delta = await createCard(page, {
    name: `${prefix} Delta`,
    issuer: 'Example Bank',
    due_day: 15,
    statement_day: 5,
  });

  const bravoDue = addDaysIso(today, 3);
  const charlieDue = addDaysIso(today, 1);
  const deltaDue = addDaysIso(today, -2);
  const alphaDue = addDaysIso(today, 10);

  await upsertBill(page, alpha.id, previousMonth, {
    statement_date: `${previousMonth}-05`,
    due_date: `${previousMonth}-20`,
    statement_amount_paise: 150_000,
    paid_amount_paise: 150_000,
    paid_on: today,
    status: 'paid',
  });
  await upsertBill(page, alpha.id, billingMonth, {
    statement_date: `${billingMonth}-20`,
    due_date: alphaDue,
    statement_amount_paise: 250_000,
    status: 'unpaid',
  });
  await upsertBill(page, bravo.id, billingMonth, {
    statement_date: `${billingMonth}-10`,
    due_date: bravoDue,
    statement_amount_paise: 120_000,
    status: 'unpaid',
  });
  await upsertBill(page, charlie.id, billingMonth, {
    statement_date: `${billingMonth}-25`,
    due_date: charlieDue,
    statement_amount_paise: 300_000,
    paid_amount_paise: 300_000,
    paid_on: today,
    status: 'paid',
  });
  await upsertBill(page, delta.id, billingMonth, {
    statement_date: `${billingMonth}-05`,
    due_date: deltaDue,
    statement_amount_paise: 400_000,
    paid_amount_paise: 100_000,
    status: 'partial',
  });

  await page.reload();
  const table = page.locator('table.cc-bills-table');
  await expect(table).toBeVisible();
  await assertNoHorizontalOverflow(page, 'credit cards desktop');

  const nameFor = (token: string) => `${prefix} ${token}`;
  const ourOrder = async () =>
    (await table.locator('tbody .cc-card-name-btn').allTextContents())
      .map((text) => text.trim())
      .filter((text) => text.startsWith(prefix));

  const headerButton = (label: string) =>
    table.locator('thead').getByRole('button', { name: label, exact: true });
  const headerCell = (label: string) =>
    table.locator('thead th').filter({ hasText: label });

  // Default order: unpaid/partial first by due date, paid last.
  expect(await ourOrder()).toEqual([
    nameFor('Delta'),
    nameFor('Bravo'),
    nameFor('Alpha'),
    nameFor('Charlie'),
  ]);

  // Sort by Card/Name and toggle direction with aria-sort plus visible indicator.
  await headerButton('Card').click();
  await expect(headerCell('Card')).toHaveAttribute('aria-sort', 'ascending');
  await expect(headerButton('Card')).toContainText('▲');
  await expect(headerCell('Stmt date')).toHaveAttribute('aria-sort', 'none');
  expect(await ourOrder()).toEqual([
    nameFor('Alpha'),
    nameFor('Bravo'),
    nameFor('Charlie'),
    nameFor('Delta'),
  ]);
  await headerButton('Card').click();
  await expect(headerCell('Card')).toHaveAttribute('aria-sort', 'descending');
  await expect(headerButton('Card')).toContainText('▼');
  expect(await ourOrder()).toEqual([
    nameFor('Delta'),
    nameFor('Charlie'),
    nameFor('Bravo'),
    nameFor('Alpha'),
  ]);

  // Sort by Stmt date.
  await headerButton('Stmt date').click();
  await expect(headerCell('Stmt date')).toHaveAttribute('aria-sort', 'ascending');
  await expect(headerCell('Card')).toHaveAttribute('aria-sort', 'none');
  expect(await ourOrder()).toEqual([
    nameFor('Delta'),
    nameFor('Bravo'),
    nameFor('Alpha'),
    nameFor('Charlie'),
  ]);
  await headerButton('Stmt date').click();
  await expect(headerCell('Stmt date')).toHaveAttribute('aria-sort', 'descending');
  expect(await ourOrder()).toEqual([
    nameFor('Charlie'),
    nameFor('Alpha'),
    nameFor('Bravo'),
    nameFor('Delta'),
  ]);

  // Sort by Due date.
  await headerButton('Due date').click();
  await expect(headerCell('Due date')).toHaveAttribute('aria-sort', 'ascending');
  expect(await ourOrder()).toEqual([
    nameFor('Delta'),
    nameFor('Charlie'),
    nameFor('Bravo'),
    nameFor('Alpha'),
  ]);
  await headerButton('Due date').click();
  await expect(headerCell('Due date')).toHaveAttribute('aria-sort', 'descending');
  expect(await ourOrder()).toEqual([
    nameFor('Alpha'),
    nameFor('Bravo'),
    nameFor('Charlie'),
    nameFor('Delta'),
  ]);

  // Sort by Status (Overdue, Unpaid, Paid, No bill).
  await headerButton('Status').click();
  await expect(headerCell('Status')).toHaveAttribute('aria-sort', 'ascending');
  expect(await ourOrder()).toEqual([
    nameFor('Delta'),
    nameFor('Bravo'),
    nameFor('Alpha'),
    nameFor('Charlie'),
  ]);
  await headerButton('Status').click();
  await expect(headerCell('Status')).toHaveAttribute('aria-sort', 'descending');
  expect(await ourOrder()).toEqual([
    nameFor('Charlie'),
    nameFor('Alpha'),
    nameFor('Bravo'),
    nameFor('Delta'),
  ]);

  // Due date urgency: urgent red styling for unpaid/partial < 7 days, never for paid.
  const rowFor = (token: string) =>
    table.locator('tbody tr').filter({ hasText: nameFor(token) });
  const bravoDueCell = rowFor('Bravo').locator('td').nth(2);
  await expect(bravoDueCell).toContainText('Due in 3 days');
  await expect(bravoDueCell).toContainText(/\d{1,2} [A-Z][a-z]{2} \d{4}/);
  await expect(bravoDueCell.locator('div.cc-due-urgent').first()).toHaveCSS(
    'color',
    'rgb(184, 50, 50)',
  );
  const deltaDueCell = rowFor('Delta').locator('td').nth(2);
  await expect(deltaDueCell).toContainText('Overdue by 2 days');
  await expect(deltaDueCell.locator('div.cc-due-urgent').first()).toBeVisible();
  const alphaDueCell = rowFor('Alpha').locator('td').nth(2);
  await expect(alphaDueCell).toContainText('Due in 10 days');
  await expect(alphaDueCell.locator('.cc-due-urgent')).toHaveCount(0);
  const charlieDueCell = rowFor('Charlie').locator('td').nth(2);
  await expect(charlieDueCell).toContainText(shortDate(charlieDue));
  await expect(charlieDueCell.locator('.cc-due-urgent')).toHaveCount(0);

  // Card name opens the accessible stats sheet with totals and card details.
  const alphaButton = table.getByRole('button', { name: nameFor('Alpha'), exact: true });
  await alphaButton.click();
  const statsDialog = page.getByRole('dialog', { name: nameFor('Alpha') });
  await expect(statsDialog).toBeVisible();
  await expect(statsDialog.getByRole('heading', { name: nameFor('Alpha') })).toBeFocused();
  const statItem = (label: string) =>
    statsDialog
      .locator('.cc-stats-item')
      .filter({ hasText: new RegExp(`^${label.replace(/[.*+?^${}()|[\]\\]/g, '\\$&')}`) });
  await expect(statItem('Total spent')).toContainText(formatInr(400_000));
  await expect(statItem('Total spent')).toContainText('2 bills');
  await expect(statItem('Selected month')).toContainText(formatInr(250_000));
  await expect(statItem('Paid')).toContainText(formatInr(150_000));
  await expect(statItem('Outstanding')).toContainText(formatInr(250_000));
  await expect(statItem('Average statement')).toContainText(formatInr(200_000));
  const details = statsDialog.locator('.cc-stats-section').filter({ hasText: 'Card details' });
  await expect(details).toContainText('Example Bank');
  await expect(details).toContainText('Statement day');
  await expect(details).toContainText('Active');
  await assertNoHorizontalOverflow(page, 'credit cards stats desktop');
  await page.keyboard.press('Escape');
  await expect(statsDialog).toHaveCount(0);
  await expect(alphaButton).toBeFocused();

  // All cards table uses the same sortable header pattern.
  await page.getByRole('button', { name: /^All cards \(/ }).click();
  const allCardsRegion = page.getByRole('region', { name: 'All active credit cards' });
  const allCardsTable = allCardsRegion.locator('table');
  await expect(allCardsTable).toBeVisible();
  const allOrder = async () =>
    (await allCardsTable.locator('tbody .cc-card-name-btn').allTextContents())
      .map((text) => text.trim())
      .filter((text) => text.startsWith(prefix));
  const allHeaderButton = (label: string) =>
    allCardsTable.locator('thead').getByRole('button', { name: label, exact: true });
  const allHeaderCell = (label: string) =>
    allCardsTable.locator('thead th').filter({ hasText: label });
  expect(await allOrder()).toEqual([
    nameFor('Alpha'),
    nameFor('Bravo'),
    nameFor('Charlie'),
    nameFor('Delta'),
  ]);
  await allHeaderButton('Card').click();
  await expect(allHeaderCell('Card')).toHaveAttribute('aria-sort', 'ascending');
  await expect(allHeaderButton('Card')).toContainText('▲');
  await allHeaderButton('Card').click();
  await expect(allHeaderCell('Card')).toHaveAttribute('aria-sort', 'descending');
  await expect(allHeaderButton('Card')).toContainText('▼');
  expect(await allOrder()).toEqual([
    nameFor('Delta'),
    nameFor('Charlie'),
    nameFor('Bravo'),
    nameFor('Alpha'),
  ]);

  // Statement/due day sort uses the seeded day values and toggles direction.
  await allHeaderButton('Stmt / Due day').click();
  await expect(allHeaderCell('Stmt / Due day')).toHaveAttribute('aria-sort', 'ascending');
  await expect(allHeaderCell('Card')).toHaveAttribute('aria-sort', 'none');
  await expect(allHeaderButton('Stmt / Due day')).toContainText('▲');
  expect(await allOrder()).toEqual([
    nameFor('Delta'),
    nameFor('Bravo'),
    nameFor('Alpha'),
    nameFor('Charlie'),
  ]);
  await allHeaderButton('Stmt / Due day').click();
  await expect(allHeaderCell('Stmt / Due day')).toHaveAttribute('aria-sort', 'descending');
  await expect(allHeaderButton('Stmt / Due day')).toContainText('▼');
  expect(await allOrder()).toEqual([
    nameFor('Charlie'),
    nameFor('Alpha'),
    nameFor('Bravo'),
    nameFor('Delta'),
  ]);

  // Status sort toggles direction; all active cards tie on Active and sort by name.
  await allHeaderButton('Status').click();
  await expect(allHeaderCell('Status')).toHaveAttribute('aria-sort', 'ascending');
  await expect(allHeaderCell('Stmt / Due day')).toHaveAttribute('aria-sort', 'none');
  await expect(allHeaderButton('Status')).toContainText('▲');
  expect(await allOrder()).toEqual([
    nameFor('Alpha'),
    nameFor('Bravo'),
    nameFor('Charlie'),
    nameFor('Delta'),
  ]);
  await allHeaderButton('Status').click();
  await expect(allHeaderCell('Status')).toHaveAttribute('aria-sort', 'descending');
  await expect(allHeaderButton('Status')).toContainText('▼');
  expect(await allOrder()).toEqual([
    nameFor('Delta'),
    nameFor('Charlie'),
    nameFor('Bravo'),
    nameFor('Alpha'),
  ]);

  await allCardsTable.getByRole('button', { name: nameFor('Alpha'), exact: true }).click();
  const allStatsDialog = page.getByRole('dialog', { name: nameFor('Alpha') });
  await expect(allStatsDialog).toBeVisible();
  await page.keyboard.press('Escape');

  // Mobile urgency styling and stats sheet from a mobile card name.
  await page.setViewportSize({ width: 390, height: 844 });
  await page.getByRole('button', { name: /^Bills due \(/ }).click();
  const mobileList = page.locator('ul.mobile-card-list');
  await expect(mobileList).toBeVisible();
  const mobileBravo = mobileList.locator('li.mobile-card').filter({ hasText: nameFor('Bravo') });
  const mobileBravoUrgent = mobileBravo.locator('.cc-due-urgent');
  await expect(mobileBravoUrgent).toContainText(/Due \d{1,2} [A-Z][a-z]{2} \d{4} · Due in 3 days/);
  await expect(mobileBravoUrgent).toHaveCSS('color', 'rgb(184, 50, 50)');
  const mobileCharlie = mobileList
    .locator('li.mobile-card')
    .filter({ hasText: nameFor('Charlie') });
  await expect(mobileCharlie).toContainText(shortDate(charlieDue));
  await expect(mobileCharlie.locator('.cc-due-urgent')).toHaveCount(0);
  await assertNoHorizontalOverflow(page, 'credit cards mobile');

  const mobileAlphaButton = mobileList.getByRole('button', {
    name: nameFor('Alpha'),
    exact: true,
  });
  await mobileAlphaButton.click();
  const mobileStatsDialog = page.getByRole('dialog', { name: nameFor('Alpha') });
  await expect(mobileStatsDialog).toBeVisible();
  await expect(mobileStatsDialog).toContainText(formatInr(400_000));
  await assertNoHorizontalOverflow(page, 'credit cards mobile stats');
  await page.keyboard.press('Escape');
  await expect(mobileStatsDialog).toHaveCount(0);
  await expect(mobileAlphaButton).toBeFocused();
});

test('fee waivers can be edited on desktop and mobile with validation, focus and progress updates', async ({
  page,
}) => {
  await page.goto('/credit-cards');
  const today = await browserToday(page);
  const billingMonth = today.slice(0, 7);
  const suffix = uniqueSuffix();
  const cardName = `CC Waiver ${suffix}`;
  const card = await createCard(page, {
    name: cardName,
    issuer: 'Example Bank',
    due_day: 12,
    statement_day: 5,
    annual_fee_paise: 200_000,
    fee_waiver_spend_paise: 1_000_000,
    fee_renewal_month: 3,
  });
  await upsertBill(page, card.id, billingMonth, {
    statement_date: `${billingMonth}-05`,
    due_date: addDaysIso(today, 5),
    statement_amount_paise: 500_000,
    status: 'unpaid',
  });

  await page.reload();
  await page.getByRole('button', { name: /^Fee waivers \(/ }).click();
  const desktopRegion = page.getByRole('region', { name: 'Annual fee waiver progress' });
  const desktopRow = desktopRegion.locator('tbody tr').filter({ hasText: cardName });
  await expect(desktopRow).toBeVisible();
  await expect(desktopRow).toContainText(formatInr(200_000));
  await expect(desktopRow).toContainText('Mar');
  await expect(desktopRow).toContainText(formatInr(500_000));
  await expect(desktopRow).toContainText(formatInr(1_000_000));
  await expect(desktopRow).toContainText('50%');
  await expect(desktopRow.getByRole('img', { name: '50% of waiver target' })).toBeVisible();
  await assertNoHorizontalOverflow(page, 'fee waivers desktop');

  const desktopEdit = desktopRow.getByRole('button', {
    name: `Edit fee waiver for ${cardName}`,
  });
  await expect(desktopEdit).toBeVisible();
  await desktopEdit.click();
  let dialog = page.getByRole('dialog', { name: 'Edit credit card' });
  await expect(dialog).toBeVisible();
  await expect(
    dialog.getByRole('heading', { name: 'Annual fee and waiver' }),
  ).toBeVisible();
  const annualFeeInput = dialog.locator('#cc-annual-fee');
  const waiverSpendInput = dialog.locator('#cc-waiver-spend');
  const renewalSelect = dialog.locator('#cc-renewal-month');
  await expect(annualFeeInput).toHaveValue('2000');
  await expect(waiverSpendInput).toHaveValue('10000');
  await expect(renewalSelect).toHaveValue('3');
  await assertNoHorizontalOverflow(page, 'fee waiver editor desktop');

  // Client validation focuses the first invalid field and summarizes both errors.
  await annualFeeInput.fill('abc');
  await waiverSpendInput.fill('-5');
  await dialog.getByRole('button', { name: 'Save changes' }).click();
  await expect(dialog.getByRole('alert').first()).toContainText(
    'Fix the 2 highlighted fields before saving.',
  );
  await expect(annualFeeInput).toHaveAttribute('aria-invalid', 'true');
  await expect(waiverSpendInput).toHaveAttribute('aria-invalid', 'true');
  await expect(annualFeeInput).toBeFocused();
  await expect(
    dialog.getByText('Enter a valid non-negative amount.').first(),
  ).toBeVisible();

  // Cancel and Escape both return focus to the row's Edit control.
  await dialog.getByRole('button', { name: 'Cancel' }).click();
  await expect(dialog).toHaveCount(0);
  await expect(desktopEdit).toBeFocused();

  await desktopEdit.click();
  dialog = page.getByRole('dialog', { name: 'Edit credit card' });
  await expect(dialog).toBeVisible();
  await page.keyboard.press('Escape');
  await expect(dialog).toHaveCount(0);
  await expect(desktopEdit).toBeFocused();

  // Saving updates fee, renewal, target and waiver progress, and keeps focus on the row.
  await desktopEdit.click();
  dialog = page.getByRole('dialog', { name: 'Edit credit card' });
  await dialog.locator('#cc-annual-fee').fill('2500');
  await dialog.locator('#cc-waiver-spend').fill('4000');
  await dialog.locator('#cc-renewal-month').selectOption('6');
  await dialog.getByRole('button', { name: 'Save changes' }).click();
  await expect(dialog).toHaveCount(0);
  await expect(
    page.getByRole('status').filter({ hasText: `${cardName} updated.` }),
  ).toBeVisible();
  await expect(desktopRow).toContainText(formatInr(250_000));
  await expect(desktopRow).toContainText('Jun');
  await expect(desktopRow).toContainText(formatInr(400_000));
  await expect(desktopRow).toContainText('Waived');
  await expect(
    desktopRow.getByRole('img', { name: '100% of waiver target' }),
  ).toBeVisible();
  await expect(desktopEdit).toBeFocused();
  await assertNoHorizontalOverflow(page, 'fee waivers desktop updated');

  const cardsAfterDesktopSave = await apiGetJson<WaiverCardRow[]>(
    page,
    '/api/v1/credit-cards',
  );
  const savedDesktop = cardsAfterDesktopSave.find((item) => item.id === card.id);
  expect(savedDesktop?.annual_fee_paise).toBe(250_000);
  expect(savedDesktop?.fee_waiver_spend_paise).toBe(400_000);
  expect(savedDesktop?.fee_renewal_month).toBe(6);

  // Mobile card has the same Edit action with a 40px touch target.
  await page.setViewportSize({ width: 390, height: 844 });
  const mobileList = page.locator('ul.mobile-card-list');
  const mobileCard = mobileList.locator('li.mobile-card').filter({ hasText: cardName });
  await expect(mobileCard).toBeVisible();
  await expect(mobileCard).toContainText(formatInr(250_000));
  await expect(mobileCard).toContainText('Jun');
  await expect(mobileCard).toContainText(formatInr(400_000));
  await expect(mobileCard).toContainText('Waived');
  await assertNoHorizontalOverflow(page, 'fee waivers mobile');

  const mobileEdit = mobileCard.getByRole('button', {
    name: `Edit fee waiver for ${cardName}`,
  });
  await expect(mobileEdit).toBeVisible();
  const editBox = await mobileEdit.boundingBox();
  expect(editBox?.height ?? 0).toBeGreaterThanOrEqual(40);
  await mobileEdit.click();
  dialog = page.getByRole('dialog', { name: 'Edit credit card' });
  await expect(dialog).toBeVisible();
  await dialog.locator('#cc-annual-fee').fill('3000');
  await dialog.locator('#cc-waiver-spend').fill('10000');
  await dialog.locator('#cc-renewal-month').selectOption('12');
  await dialog.getByRole('button', { name: 'Save changes' }).click();
  await expect(dialog).toHaveCount(0);
  await expect(mobileCard).toContainText(formatInr(300_000));
  await expect(mobileCard).toContainText('Dec');
  await expect(mobileCard).toContainText('50%');
  await expect(mobileCard.getByRole('img', { name: '50% of waiver target' })).toBeVisible();
  await expect(mobileEdit).toBeFocused();
  await assertNoHorizontalOverflow(page, 'fee waivers mobile updated');

  // Clearing both fee and target removes the row; focus falls back to Add card.
  await mobileEdit.click();
  dialog = page.getByRole('dialog', { name: 'Edit credit card' });
  await dialog.locator('#cc-annual-fee').fill('');
  await dialog.locator('#cc-waiver-spend').fill('');
  await dialog.getByRole('button', { name: 'Save changes' }).click();
  await expect(dialog).toHaveCount(0);
  await expect(desktopRow).toHaveCount(0);
  await expect(mobileCard).toHaveCount(0);
  await expect(
    page.getByRole('button', { name: 'Add card', exact: true }),
  ).toBeFocused();
  await assertNoHorizontalOverflow(page, 'fee waivers mobile empty');
});

test('closed cards record and display their closed date through the UI flow', async ({
  page,
}) => {
  await page.goto('/credit-cards');
  const today = await browserToday(page);
  const suffix = uniqueSuffix();
  const cardName = `Closed Flow ${suffix}`;
  const card = await createCard(page, {
    name: cardName,
    issuer: 'Closure Bank',
    due_day: 9,
    statement_day: 4,
  });

  await page.reload();
  await page.getByRole('button', { name: /^All cards \(/ }).click();
  const allCardsRegion = page.getByRole('region', { name: 'All active credit cards' });
  const row = allCardsRegion.locator('tbody tr').filter({ hasText: cardName });
  await expect(row).toBeVisible();
  await row.getByRole('button', { name: `Actions for ${cardName}` }).click();
  await page.getByRole('menuitem', { name: 'Close card' }).click();
  await expect(page.getByRole('heading', { name: `Close ${cardName}?` })).toBeVisible();
  await page.locator('.confirm-panel').getByRole('button', { name: 'Close card' }).click();
  await expect(page.getByText(`${cardName} moved to Closed.`)).toBeVisible();

  const cardsAfterClose = await apiGetJson<CardRow[]>(page, '/api/v1/credit-cards');
  const closedCard = cardsAfterClose.find((item) => item.id === card.id);
  expect(closedCard?.status).toBe('closed');
  expect(closedCard?.closed_on).toBe(today);

  await page.getByRole('button', { name: /^Closed \(/ }).click();
  const closedRegion = page.getByRole('region', { name: 'Closed credit cards' });
  const closedRow = closedRegion.locator('tbody tr').filter({ hasText: cardName });
  await expect(closedRow).toBeVisible();
  const closedLabel = `Closed ${shortDate(today)}`;
  await expect(closedRow).toContainText(closedLabel);

  await closedRegion.getByRole('button', { name: cardName, exact: true }).click();
  const statsDialog = page.getByRole('dialog', { name: cardName });
  await expect(statsDialog).toBeVisible();
  const details = statsDialog.locator('.cc-stats-section').filter({ hasText: 'Card details' });
  await expect(details).toContainText(closedLabel);
  await page.keyboard.press('Escape');

  await page.setViewportSize({ width: 390, height: 844 });
  const mobileClosed = page
    .locator('ul.mobile-card-list li.mobile-card')
    .filter({ hasText: cardName });
  await expect(mobileClosed).toBeVisible();
  await expect(mobileClosed).toContainText(closedLabel);
  await assertNoHorizontalOverflow(page, 'closed cards mobile');

  await mobileClosed.getByRole('button', { name: `Actions for ${cardName}` }).click();
  await page.getByRole('menuitem', { name: 'Reopen card' }).click();
  await expect(mobileClosed).toHaveCount(0);
  const cardsAfterReopen = await apiGetJson<CardRow[]>(page, '/api/v1/credit-cards');
  const reopenedCard = cardsAfterReopen.find((item) => item.id === card.id);
  expect(reopenedCard?.status).toBe('active');
  expect(reopenedCard?.closed_on).toBeNull();
});

test('expense form hides closed cards for new entries and keeps a linked closed card when editing', async ({
  page,
}) => {
  await page.goto('/credit-cards');
  const today = await browserToday(page);
  const suffix = uniqueSuffix();
  const activeName = `Expense Active ${suffix}`;
  const closedName = `Expense Closed ${suffix}`;
  const otherClosedName = `Expense Other Closed ${suffix}`;
  const expenseLabel = `Legacy closed card expense ${suffix}`;

  await createCard(page, { name: activeName, due_day: 5 });
  const closed = await createCard(page, { name: closedName, due_day: 6 });
  const otherClosed = await createCard(page, { name: otherClosedName, due_day: 7 });
  await apiJson(page, 'PATCH', `/api/v1/credit-cards/${closed.id}`, { status: 'closed' });
  await apiJson(page, 'PATCH', `/api/v1/credit-cards/${otherClosed.id}`, {
    status: 'closed',
  });
  const categories = await apiGetJson<Array<{ id: number; name: string }>>(
    page,
    '/api/v1/expense-categories',
  );
  expect(categories.length).toBeGreaterThan(0);
  const createdExpense = await apiJson<ExpenseRow>(page, 'POST', '/api/v1/expenses', {
    on: today,
    label: expenseLabel,
    amount_paise: 12_345,
    category_id: categories[0].id,
    owner: E2E_NAME,
    payment_method: 'credit_card',
    credit_card_id: closed.id,
  });
  expect(createdExpense.credit_card_id).toBe(closed.id);

  await page.goto('/expenses');
  await expect(page.getByRole('heading', { name: 'Spending calendar' })).toBeVisible();
  const historyRow = page
    .locator('.exp-day-panel .exp-day-row')
    .filter({ hasText: expenseLabel });
  await expect(historyRow).toBeVisible();
  await expect(historyRow).toContainText(closedName);

  // New expense: only active cards are offered.
  await page.getByRole('button', { name: /^Add expense for / }).first().click();
  const addDialog = page.getByRole('dialog', { name: 'Add expense' });
  await expect(addDialog).toBeVisible();
  await addDialog.locator('#exp-payment').selectOption('credit_card');
  const addOptions = await addDialog.locator('#exp-card option').allTextContents();
  expect(addOptions.some((text) => text.includes(activeName))).toBe(true);
  expect(addOptions.some((text) => text.includes(closedName))).toBe(false);
  expect(addOptions.some((text) => text.includes(otherClosedName))).toBe(false);
  expect(addOptions.join(' ')).not.toContain('(closed)');
  await page.keyboard.press('Escape');
  await expect(addDialog).toHaveCount(0);

  // Legacy edit: the linked closed card stays available and marked closed; other closed cards do not.
  await page.getByRole('button', { name: `Edit ${expenseLabel}` }).click();
  const editDialog = page.getByRole('dialog', { name: 'Edit expense' });
  await expect(editDialog).toBeVisible();
  await expect(editDialog.locator('#exp-payment')).toHaveValue('credit_card');
  await expect(editDialog.locator('#exp-card')).toHaveValue(String(closed.id));
  const editOptions = await editDialog.locator('#exp-card option').allTextContents();
  expect(editOptions.some((text) => text.includes(activeName))).toBe(true);
  expect(
    editOptions.some((text) => text.includes(closedName) && text.includes('(closed)')),
  ).toBe(true);
  expect(editOptions.some((text) => text.includes(otherClosedName))).toBe(false);

  await editDialog.locator('#exp-amount').fill('200');
  await editDialog.getByRole('button', { name: 'Save changes' }).click();
  await expect(editDialog).toHaveCount(0);
  const expensesAfterSave = await apiGetJson<{ items: ExpenseRow[] }>(
    page,
    `/api/v1/expenses?q=${encodeURIComponent(expenseLabel)}`,
  );
  const saved = expensesAfterSave.items.find((item) => item.label === expenseLabel);
  expect(saved?.credit_card_id).toBe(closed.id);
  expect(saved?.amount_paise).toBe(20_000);
});
