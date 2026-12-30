import type { Locator, Page } from '@playwright/test';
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

async function expectModalBackdrop(
  dialog: Locator,
  label: string,
): Promise<void> {
  const backdrop = dialog.locator('xpath=parent::*');
  await expect(backdrop).toHaveClass(/sheet-backdrop/);
  const metrics = await backdrop.evaluate((element) => {
    const rect = element.getBoundingClientRect();
    const style = window.getComputedStyle(element);
    return {
      position: style.position,
      top: rect.top,
      left: rect.left,
      width: rect.width,
      height: rect.height,
      viewportWidth: window.innerWidth,
      viewportHeight: window.innerHeight,
    };
  });
  expect(metrics.position, `${label} backdrop position`).toBe('fixed');
  expect(metrics.top, `${label} backdrop top`).toBeLessThanOrEqual(1);
  expect(metrics.left, `${label} backdrop left`).toBeLessThanOrEqual(1);
  expect(
    metrics.width,
    `${label} backdrop width`,
  ).toBeGreaterThanOrEqual(metrics.viewportWidth - 2);
  expect(
    metrics.height,
    `${label} backdrop height`,
  ).toBeGreaterThanOrEqual(metrics.viewportHeight - 2);
}

const SHORT_MONTHS = [
  'Jan',
  'Feb',
  'Mar',
  'Apr',
  'May',
  'Jun',
  'Jul',
  'Aug',
  'Sep',
  'Oct',
  'Nov',
  'Dec',
];

function shortDate(iso: string): string {
  const [year, month, day] = iso.split('-').map(Number);
  return `${day} ${SHORT_MONTHS[month - 1]} ${year}`;
}

function shortMonth(monthKey: string): string {
  const [year, month] = monthKey.split('-').map(Number);
  return `${SHORT_MONTHS[month - 1]} ${year}`;
}

const FULL_MONTHS = [
  'January',
  'February',
  'March',
  'April',
  'May',
  'June',
  'July',
  'August',
  'September',
  'October',
  'November',
  'December',
];

function fullMonth(monthKey: string): string {
  const [year, month] = monthKey.split('-').map(Number);
  return `${FULL_MONTHS[month - 1]} ${year}`;
}

interface ApiCreditCard {
  id: number;
  name: string;
  status: string;
  credit_limit_paise: number | null;
}

interface ApiCreditCardBill {
  id: number;
  credit_card_id: number;
  billing_month: string;
  due_date: string;
  statement_amount_paise: number;
  paid_amount_paise: number;
  status: string;
}

function unpaidPaise(bill: ApiCreditCardBill): number {
  if (bill.status === 'paid') return 0;
  return Math.max(0, bill.statement_amount_paise - bill.paid_amount_paise);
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
  await expect(headerCell('Statement')).toHaveAttribute('aria-sort', 'none');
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

  // Sort by Statement date.
  await headerButton('Statement').click();
  await expect(headerCell('Statement')).toHaveAttribute('aria-sort', 'ascending');
  await expect(headerCell('Card')).toHaveAttribute('aria-sort', 'none');
  expect(await ourOrder()).toEqual([
    nameFor('Delta'),
    nameFor('Bravo'),
    nameFor('Alpha'),
    nameFor('Charlie'),
  ]);
  await headerButton('Statement').click();
  await expect(headerCell('Statement')).toHaveAttribute('aria-sort', 'descending');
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
  const bravoDueCell = rowFor('Bravo').locator('td').nth(1);
  await expect(bravoDueCell).toContainText('Due in 3 days');
  await expect(bravoDueCell).toContainText(/\d{1,2} [A-Z][a-z]{2} \d{4}/);
  await expect(bravoDueCell.locator('div.cc-due-urgent').first()).toHaveCSS(
    'color',
    'rgb(185, 49, 56)',
  );
  const deltaDueCell = rowFor('Delta').locator('td').nth(1);
  await expect(deltaDueCell).toContainText('Overdue by 2 days');
  await expect(deltaDueCell.locator('div.cc-due-urgent').first()).toBeVisible();
  const alphaDueCell = rowFor('Alpha').locator('td').nth(1);
  await expect(alphaDueCell).toContainText('Due in 10 days');
  await expect(alphaDueCell.locator('.cc-due-urgent')).toHaveCount(0);
  const charlieDueCell = rowFor('Charlie').locator('td').nth(1);
  await expect(charlieDueCell).toContainText(shortDate(charlieDue));
  await expect(charlieDueCell.locator('.cc-due-urgent')).toHaveCount(0);

  // Card name opens the redesigned stats modal directly (no duplicate icon button).
  const alphaButton = table.getByRole('button', { name: nameFor('Alpha'), exact: true });
  await expect(table.getByRole('button', { name: `View stats for ${nameFor('Alpha')}` })).toHaveCount(0);
  await alphaButton.click();
  const statsDialog = page.getByRole('dialog', { name: nameFor('Alpha') });
  await expect(statsDialog).toBeVisible();
  await expect(statsDialog.getByRole('heading', { name: nameFor('Alpha') })).toBeFocused();
  const statsTabs = statsDialog.getByRole('tablist', { name: 'Card stats sections' });
  await expect(statsTabs.getByRole('tab', { name: 'Spending history' })).toHaveAttribute(
    'aria-selected',
    'true',
  );
  await expect(statsTabs.getByRole('tab', { name: 'Card details' })).toHaveAttribute(
    'aria-selected',
    'false',
  );
  const totalBilled = statsDialog.locator('.cc-stats-total');
  await expect(totalBilled).toContainText('Total billed');
  await expect(totalBilled).toContainText(formatInr(400_000));
  await expect(totalBilled).toContainText('Sum of monthly statement amounts');
  const statItem = (label: string) =>
    statsDialog
      .locator('.cc-stats-item')
      .filter({ hasText: new RegExp(`^${label.replace(/[.*+?^${}()|[\]\\]/g, '\\$&')}`) });
  // Hide the duplicate YTD tile only when every bill falls in the selected year.
  const alphaSelectedYear = billingMonth.slice(0, 4);
  const alphaYtdPaise =
    (previousMonth.startsWith(alphaSelectedYear) ? 150_000 : 0) + 250_000;
  if (alphaYtdPaise === 400_000) {
    await expect(statItem('YTD')).toHaveCount(0);
  } else {
    await expect(statItem(`YTD ${alphaSelectedYear}`)).toContainText(
      formatInr(alphaYtdPaise),
    );
  }
  await expect(statItem('Average statement')).toContainText(formatInr(200_000));
  await expect(statItem('Paid')).toContainText(formatInr(150_000));
  await expect(statItem('Outstanding')).toContainText(formatInr(250_000));
  const historyRows = statsDialog.locator('.cc-history-table tbody tr');
  await expect(historyRows).toHaveCount(2);
  await expect(historyRows.nth(0)).toContainText(shortMonth(billingMonth));
  await expect(historyRows.nth(1)).toContainText(shortMonth(previousMonth));
  await expect(historyRows.nth(0)).toContainText(formatInr(250_000));
  await expect(statsDialog).not.toContainText('Total spent');

  // Card details tab keeps static card info and has no PDF password reveal.
  await statsTabs.getByRole('tab', { name: 'Card details' }).click();
  await expect(statsTabs.getByRole('tab', { name: 'Card details' })).toHaveAttribute(
    'aria-selected',
    'true',
  );
  const details = statsDialog.locator('.cc-stats-panel:not([hidden])');
  await expect(details).toContainText('Example Bank');
  await expect(details).toContainText('Statement day');
  await expect(details).toContainText('Active');
  await expect(details).toContainText('Fee waiver target');
  await expect(statsDialog).not.toContainText('PDF password');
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

  // Clear sort returns to the default card order on desktop too.
  await page.getByRole('button', { name: 'Clear sort' }).click();
  await expect(allHeaderCell('Stmt / Due day')).toHaveAttribute('aria-sort', 'none');
  expect(await allOrder()).toEqual([
    nameFor('Alpha'),
    nameFor('Bravo'),
    nameFor('Charlie'),
    nameFor('Delta'),
  ]);

  await allCardsTable.getByRole('button', { name: nameFor('Alpha'), exact: true }).click();
  const allStatsDialog = page.getByRole('dialog', { name: nameFor('Alpha') });
  await expect(allStatsDialog).toBeVisible();
  await page.keyboard.press('Escape');

  // Mobile urgency styling and stats sheet from a mobile card name.
  await page.setViewportSize({ width: 390, height: 844 });
  await page.getByRole('button', { name: /^Bills \(/ }).click();
  const mobileList = page.locator('ul.mobile-card-list');
  await expect(mobileList).toBeVisible();
  const mobileBravo = mobileList.locator('li.mobile-card').filter({ hasText: nameFor('Bravo') });
  const mobileBravoUrgent = mobileBravo.locator('.cc-due-urgent');
  await expect(mobileBravoUrgent).toContainText(/Due \d{1,2} [A-Z][a-z]{2} \d{4} · Due in 3 days/);
  await expect(mobileBravoUrgent).toHaveCSS('color', 'rgb(185, 49, 56)');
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
  const mobileStatsBox = await mobileStatsDialog.boundingBox();
  expect(mobileStatsBox?.width ?? 0).toBeGreaterThanOrEqual(389);
  expect(mobileStatsBox?.height ?? 0).toBeGreaterThanOrEqual(800);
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
    owner: E2E_NAME,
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
  const closeDialog = page.getByRole('dialog', { name: `Close ${cardName}?` });
  await expect(closeDialog).toBeVisible();
  await expect(
    closeDialog.getByRole('heading', { name: `Close ${cardName}?` }),
  ).toBeFocused();
  await closeDialog.getByRole('button', { name: 'Close card' }).click();
  await expect(closeDialog).toHaveCount(0);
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
  // Closed status is always visible in the sticky header, and empty history has no action.
  await expect(statsDialog.locator('.sheet-head-subtitle')).toContainText(closedLabel);
  await expect(statsDialog).toContainText('No bills recorded');
  await expect(statsDialog).toContainText('No bills were recorded for this card.');
  await expect(statsDialog.getByRole('button', { name: 'Enter bill' })).toHaveCount(0);
  await statsDialog.getByRole('tab', { name: 'Card details' }).click();
  const details = statsDialog.locator('.cc-stats-panel:not([hidden])');
  await expect(details).toContainText(closedLabel);
  await page.keyboard.press('Escape');

  await page.setViewportSize({ width: 390, height: 844 });
  const mobileClosed = page
    .locator('ul.mobile-card-list li.mobile-card')
    .filter({ hasText: cardName });
  await expect(mobileClosed).toBeVisible();
  await expect(mobileClosed).toContainText(closedLabel);
  await expect(mobileClosed).toContainText(E2E_NAME);
  await assertNoHorizontalOverflow(page, 'closed cards mobile');

  await mobileClosed.getByRole('button', { name: `Actions for ${cardName}` }).click();
  await page.getByRole('menuitem', { name: 'Reopen card' }).click();
  await expect(mobileClosed).toHaveCount(0);
  const cardsAfterReopen = await apiGetJson<CardRow[]>(page, '/api/v1/credit-cards');
  const reopenedCard = cardsAfterReopen.find((item) => item.id === card.id);
  expect(reopenedCard?.status).toBe('active');
  expect(reopenedCard?.closed_on).toBeNull();
});

test('close card confirmation is a centered modal with cancel, escape, busy state and focus restore', async ({
  page,
}) => {
  await page.goto('/credit-cards');
  const today = await browserToday(page);
  const suffix = uniqueSuffix();
  const desktopName = `CC Close Modal ${suffix}`;
  const desktopCard = await createCard(page, {
    name: desktopName,
    issuer: 'Modal Bank',
    due_day: 9,
    statement_day: 4,
  });
  const mobileName = `CC Close Mobile ${suffix}`;
  const mobileCard = await createCard(page, {
    name: mobileName,
    issuer: 'Modal Bank',
    due_day: 10,
    statement_day: 5,
  });

  await page.reload();
  await page.getByRole('button', { name: /^All cards \(/ }).click();
  const allCardsRegion = page.getByRole('region', { name: 'All active credit cards' });
  const desktopRow = allCardsRegion.locator('tbody tr').filter({ hasText: desktopName });
  const desktopTrigger = desktopRow.getByRole('button', {
    name: `Actions for ${desktopName}`,
  });
  await desktopTrigger.click();
  await page.getByRole('menuitem', { name: 'Close card' }).click();

  const desktopTitle = `Close ${desktopName}?`;
  let dialog = page.getByRole('dialog', { name: desktopTitle });
  await expect(dialog).toBeVisible();
  await expect(dialog).toHaveAttribute('aria-modal', 'true');
  const desktopHeading = dialog.getByRole('heading', { name: desktopTitle });
  await expect(desktopHeading).toBeFocused();
  await expect(dialog).toContainText(
    'Closed cards move to the Closed tab and are excluded from total credit limit and future monthly prompts. Past bills remain intact.',
  );
  await expect(page.locator('.confirm-panel')).toHaveCount(0);
  await expectModalBackdrop(dialog, 'desktop close confirmation');
  const desktopBox = await dialog.boundingBox();
  const desktopViewport = page.viewportSize();
  expect(desktopBox).not.toBeNull();
  expect(desktopViewport).not.toBeNull();
  if (desktopBox && desktopViewport) {
    expect(
      Math.abs(desktopBox.x + desktopBox.width / 2 - desktopViewport.width / 2),
    ).toBeLessThanOrEqual(2);
    expect(
      Math.abs(desktopBox.y + desktopBox.height / 2 - desktopViewport.height / 2),
    ).toBeLessThanOrEqual(2);
    expect(desktopBox.y).toBeGreaterThan(120);
  }
  await assertNoHorizontalOverflow(page, 'close card modal desktop');

  const cancelButton = dialog.getByRole('button', { name: 'Cancel' });
  const desktopCancelBox = await cancelButton.boundingBox();
  expect(desktopCancelBox?.height ?? 0).toBeGreaterThanOrEqual(40);
  await cancelButton.click();
  await expect(dialog).toHaveCount(0);
  await expect(desktopTrigger).toBeFocused();

  await desktopTrigger.click();
  await page.getByRole('menuitem', { name: 'Close card' }).click();
  dialog = page.getByRole('dialog', { name: desktopTitle });
  await expect(dialog.getByRole('heading', { name: desktopTitle })).toBeFocused();
  await page.keyboard.press('Escape');
  await expect(dialog).toHaveCount(0);
  await expect(desktopTrigger).toBeFocused();

  let releaseClose: () => void = () => undefined;
  const closeGate = new Promise<void>((resolve) => {
    releaseClose = resolve;
  });
  await page.route(new RegExp(`/api/v1/credit-cards/${desktopCard.id}$`), async (route) => {
    if (route.request().method() === 'PATCH') await closeGate;
    await route.continue();
  });
  await desktopTrigger.click();
  await page.getByRole('menuitem', { name: 'Close card' }).click();
  dialog = page.getByRole('dialog', { name: desktopTitle });
  await dialog.getByRole('button', { name: 'Close card' }).click();
  const closingAction = dialog.getByRole('button', { name: 'Closing…' });
  await expect(closingAction).toBeDisabled();
  await expect(dialog.getByRole('button', { name: 'Cancel' })).toBeDisabled();
  await expect(dialog.getByRole('button', { name: 'Close dialog' })).toBeDisabled();
  await page.keyboard.press('Escape');
  await expect(dialog).toBeVisible();
  releaseClose();
  await expect(dialog).toHaveCount(0);
  await expect(
    page.getByRole('status').filter({ hasText: `${desktopName} moved to Closed.` }),
  ).toBeVisible();
  await expect(page.locator('#main-content')).toBeFocused();
  const cardsAfterDesktopClose = await apiGetJson<CardRow[]>(
    page,
    '/api/v1/credit-cards',
  );
  const closedDesktop = cardsAfterDesktopClose.find((item) => item.id === desktopCard.id);
  expect(closedDesktop?.status).toBe('closed');
  expect(closedDesktop?.closed_on).toBe(today);

  await page.setViewportSize({ width: 390, height: 844 });
  const mobileList = page.locator('ul.mobile-card-list');
  const mobileRow = mobileList.locator('li.mobile-card').filter({ hasText: mobileName });
  const mobileTrigger = mobileRow.getByRole('button', {
    name: `Actions for ${mobileName}`,
  });
  await mobileTrigger.click();
  await page.getByRole('menuitem', { name: 'Close card' }).click();
  const mobileTitle = `Close ${mobileName}?`;
  dialog = page.getByRole('dialog', { name: mobileTitle });
  await expect(dialog).toBeVisible();
  await expect(dialog.getByRole('heading', { name: mobileTitle })).toBeFocused();
  await expect(page.locator('.confirm-panel')).toHaveCount(0);
  await expectModalBackdrop(dialog, 'mobile close confirmation');
  const mobileBox = await dialog.boundingBox();
  expect(mobileBox).not.toBeNull();
  if (mobileBox) {
    expect(mobileBox.y).toBeGreaterThan(120);
    expect(mobileBox.y + mobileBox.height).toBeLessThanOrEqual(845);
    expect(mobileBox.width).toBeGreaterThanOrEqual(389);
  }
  const mobileAction = dialog.getByRole('button', { name: 'Close card' });
  const mobileCancel = dialog.getByRole('button', { name: 'Cancel' });
  expect((await mobileAction.boundingBox())?.height ?? 0).toBeGreaterThanOrEqual(40);
  expect((await mobileCancel.boundingBox())?.height ?? 0).toBeGreaterThanOrEqual(40);
  await assertNoHorizontalOverflow(page, 'close card modal mobile');
  await mobileCancel.click();
  await expect(dialog).toHaveCount(0);
  await expect(mobileTrigger).toBeFocused();

  await mobileTrigger.click();
  await page.getByRole('menuitem', { name: 'Close card' }).click();
  dialog = page.getByRole('dialog', { name: mobileTitle });
  await expect(dialog.getByRole('heading', { name: mobileTitle })).toBeFocused();
  await page.keyboard.press('Escape');
  await expect(dialog).toHaveCount(0);
  await expect(mobileTrigger).toBeFocused();

  await mobileTrigger.click();
  await page.getByRole('menuitem', { name: 'Close card' }).click();
  dialog = page.getByRole('dialog', { name: mobileTitle });
  await dialog.getByRole('button', { name: 'Close card' }).click();
  await expect(dialog).toHaveCount(0);
  await expect(
    page.getByRole('status').filter({ hasText: `${mobileName} moved to Closed.` }),
  ).toBeVisible();
  await expect(page.locator('#main-content')).toBeFocused();
  const cardsAfterMobileClose = await apiGetJson<CardRow[]>(
    page,
    '/api/v1/credit-cards',
  );
  const closedMobile = cardsAfterMobileClose.find((item) => item.id === mobileCard.id);
  expect(closedMobile?.status).toBe('closed');
  expect(closedMobile?.closed_on).toBe(today);
  await page.getByRole('button', { name: /^Closed \(/ }).click();
  await expect(
    page.locator('ul.mobile-card-list li.mobile-card').filter({ hasText: mobileName }),
  ).toBeVisible();
  await assertNoHorizontalOverflow(page, 'close card modal mobile closed tab');
});

test('delete card and bill confirmations use modal dialogs with focus restore', async ({
  page,
}) => {
  await page.goto('/credit-cards');
  const today = await browserToday(page);
  const billingMonth = today.slice(0, 7);
  const suffix = uniqueSuffix();
  const cardName = `CC Delete Modal ${suffix}`;
  const card = await createCard(page, {
    name: cardName,
    issuer: 'Delete Bank',
    due_day: 14,
    statement_day: 6,
  });
  await upsertBill(page, card.id, billingMonth, {
    statement_date: `${billingMonth}-06`,
    due_date: addDaysIso(today, 8),
    statement_amount_paise: 120_000,
    status: 'unpaid',
  });
  await page.reload();

  const billsTable = page.locator('table.cc-bills-table');
  const billRow = billsTable.locator('tbody tr').filter({ hasText: cardName });
  const billTrigger = billRow.getByRole('button', { name: `Actions for ${cardName}` });
  await billTrigger.click();
  await page.getByRole('menuitem', { name: 'Delete bill' }).click();
  const billTitle = `Delete ${cardName} bill (${fullMonth(billingMonth)}) permanently?`;
  let dialog = page.getByRole('dialog', { name: billTitle });
  await expect(dialog).toBeVisible();
  await expect(dialog.getByRole('heading', { name: billTitle })).toBeFocused();
  await expect(dialog).toContainText('This permanently deletes this monthly bill and its splits.');
  await expect(page.locator('.confirm-panel')).toHaveCount(0);
  await dialog.getByRole('button', { name: 'Cancel' }).click();
  await expect(dialog).toHaveCount(0);
  await expect(billTrigger).toBeFocused();

  await billTrigger.click();
  await page.getByRole('menuitem', { name: 'Delete bill' }).click();
  dialog = page.getByRole('dialog', { name: billTitle });
  await expect(dialog.getByRole('button', { name: 'Delete bill permanently' })).toBeVisible();
  await page.keyboard.press('Escape');
  await expect(dialog).toHaveCount(0);
  await expect(billTrigger).toBeFocused();

  await billTrigger.click();
  await page.getByRole('menuitem', { name: 'Delete bill' }).click();
  dialog = page.getByRole('dialog', { name: billTitle });
  await dialog.getByRole('button', { name: 'Delete bill permanently' }).click();
  await expect(dialog).toHaveCount(0);
  await expect(
    page.getByRole('status').filter({
      hasText: `Bill for ${cardName} (${fullMonth(billingMonth)}) deleted permanently.`,
    }),
  ).toBeVisible();
  await expect(page.locator('#main-content')).toBeFocused();

  await page.getByRole('button', { name: /^All cards \(/ }).click();
  const allCardsRegion = page.getByRole('region', { name: 'All active credit cards' });
  const cardRow = allCardsRegion.locator('tbody tr').filter({ hasText: cardName });
  const cardTrigger = cardRow.getByRole('button', { name: `Actions for ${cardName}` });
  await cardTrigger.click();
  await page.getByRole('menuitem', { name: 'Delete card' }).click();
  const cardTitle = `Delete ${cardName} permanently?`;
  dialog = page.getByRole('dialog', { name: cardTitle });
  await expect(dialog).toBeVisible();
  await expect(dialog.getByRole('heading', { name: cardTitle })).toBeFocused();
  await expect(dialog).toContainText(
    'This permanently deletes this card and all monthly bills and splits recorded for it.',
  );
  await dialog.getByRole('button', { name: 'Delete card permanently' }).click();
  await expect(dialog).toHaveCount(0);
  await expect(
    page.getByRole('status').filter({ hasText: `${cardName} deleted permanently.` }),
  ).toBeVisible();
  await expect(page.locator('#main-content')).toBeFocused();
  const cardsAfterDelete = await apiGetJson<CardRow[]>(page, '/api/v1/credit-cards');
  expect(cardsAfterDelete.some((item) => item.id === card.id)).toBe(false);
});

test('close card modal dismisses via backdrop and keeps request errors inline', async ({
  page,
}) => {
  await page.goto('/credit-cards');
  const suffix = uniqueSuffix();
  const cardName = `CC Close Error ${suffix}`;
  const card = await createCard(page, {
    name: cardName,
    issuer: 'Error Bank',
    due_day: 13,
  });
  await page.reload();
  await page.getByRole('button', { name: /^All cards \(/ }).click();
  const allCardsRegion = page.getByRole('region', { name: 'All active credit cards' });
  const row = allCardsRegion.locator('tbody tr').filter({ hasText: cardName });
  const trigger = row.getByRole('button', { name: `Actions for ${cardName}` });
  const dialogTitle = `Close ${cardName}?`;

  await trigger.click();
  await page.getByRole('menuitem', { name: 'Close card' }).click();
  let dialog = page.getByRole('dialog', { name: dialogTitle });
  await expect(dialog).toBeVisible();
  await page.locator('.sheet-backdrop').click({ position: { x: 5, y: 5 } });
  await expect(dialog).toHaveCount(0);
  await expect(trigger).toBeFocused();

  await page.route(new RegExp(`/api/v1/credit-cards/${card.id}$`), async (route) => {
    if (route.request().method() === 'PATCH') {
      await route.fulfill({
        status: 422,
        contentType: 'application/json',
        body: JSON.stringify({ detail: 'Simulated close failure.' }),
      });
      return;
    }
    await route.continue();
  });
  await trigger.click();
  await page.getByRole('menuitem', { name: 'Close card' }).click();
  dialog = page.getByRole('dialog', { name: dialogTitle });
  await dialog.getByRole('button', { name: 'Close card' }).click();
  await expect(dialog).toBeVisible();
  await expect(dialog.getByRole('alert')).toContainText('Simulated close failure.');
  await expect
    .poll(() => dialog.evaluate((element) => element.contains(document.activeElement)))
    .toBe(true);
  await page.keyboard.press('Escape');
  await expect(dialog).toHaveCount(0);
  await expect(trigger).toBeFocused();
});

test('visible Edit card actions update cards from All cards and Closed on desktop and mobile', async ({
  page,
}) => {
  await page.goto('/credit-cards');
  const suffix = uniqueSuffix();
  const cardName = `CC Edit Card ${suffix}`;
  const accessibleName = `${cardName}, ending in 4821`;
  const card = await createCard(page, {
    name: cardName,
    issuer: 'HDFC Bank',
    last4: '4821',
    owner: E2E_NAME,
    credit_limit_paise: 10_000_000,
    statement_day: 5,
    due_day: 12,
    notes: 'Initial notes',
  });
  const closedName = `CC Edit Closed ${suffix}`;
  const closedCard = await createCard(page, {
    name: closedName,
    issuer: 'Closed Bank',
    owner: E2E_NAME,
    due_day: 8,
  });
  await apiJson(page, 'PATCH', `/api/v1/credit-cards/${closedCard.id}`, {
    status: 'closed',
  });
  await page.reload();

  await page.getByRole('button', { name: /^All cards \(/ }).click();
  const allCardsRegion = page.getByRole('region', { name: 'All active credit cards' });
  const row = allCardsRegion.locator('tbody tr').filter({ hasText: cardName });
  await expect(row).toBeVisible();
  const actionsTrigger = row.getByRole('button', { name: `Actions for ${cardName}` });
  await actionsTrigger.click();
  await expect(page.getByRole('menuitem', { name: 'Edit card' })).toBeVisible();
  await page.keyboard.press('Escape');
  await expect(actionsTrigger).toBeFocused();

  const editButton = row.getByRole('button', {
    name: `Edit card ${accessibleName}`,
    exact: true,
  });
  await expect(editButton).toBeVisible();
  expect((await editButton.boundingBox())?.height ?? 0).toBeGreaterThanOrEqual(40);
  await editButton.click();
  let dialog = page.getByRole('dialog', { name: 'Edit credit card' });
  await expect(dialog).toBeVisible();
  await expect(dialog.locator('#cc-name')).toHaveValue(cardName);
  await expect(dialog.locator('#cc-last4')).toHaveValue('4821');
  await expect(dialog.locator('#cc-limit')).toHaveValue('100000');
  await expect(dialog.locator('#cc-stmt-day')).toHaveValue('5');
  await expect(dialog.locator('#cc-due-day')).toHaveValue('12');
  await expect(dialog.locator('#cc-notes')).toHaveValue('Initial notes');
  await dialog.getByRole('button', { name: 'Cancel' }).click();
  await expect(dialog).toHaveCount(0);
  await expect(editButton).toBeFocused();

  await editButton.click();
  dialog = page.getByRole('dialog', { name: 'Edit credit card' });
  await page.keyboard.press('Escape');
  await expect(dialog).toHaveCount(0);
  await expect(editButton).toBeFocused();

  await editButton.click();
  dialog = page.getByRole('dialog', { name: 'Edit credit card' });
  await dialog.locator('#cc-limit').fill('250000');
  await dialog.locator('#cc-stmt-day').fill('7');
  await dialog.locator('#cc-due-day').fill('20');
  await dialog.locator('#cc-notes').fill('Updated notes');
  await dialog.getByRole('button', { name: 'Save changes' }).click();
  await expect(dialog).toHaveCount(0);
  await expect(
    page.getByRole('status').filter({ hasText: `${cardName} updated.` }),
  ).toBeVisible();
  await expect(row).toContainText(formatInrSummaryForE2e(25_000_000));
  await expect(row).toContainText('7 / 20');
  await expect(editButton).toBeFocused();
  await assertNoHorizontalOverflow(page, 'edit card all cards desktop');

  const statsButton = row.getByRole('button', {
    name: accessibleName,
    exact: true,
  });
  await statsButton.click();
  const statsDialog = page.getByRole('dialog', { name: accessibleName });
  await expect(statsDialog).toBeVisible();
  await statsDialog.getByRole('tab', { name: 'Card details' }).click();
  const details = statsDialog.locator('.cc-stats-panel:not([hidden])');
  await expect(details).toContainText(formatInr(25_000_000));
  await expect(
    details.locator('.cc-detail-item').filter({ hasText: 'Statement day' }),
  ).toContainText('7');
  await expect(
    details.locator('.cc-detail-item').filter({ hasText: 'Due day' }),
  ).toContainText('20');
  await expect(details).toContainText('Updated notes');
  await page.keyboard.press('Escape');
  await expect(statsButton).toBeFocused();

  await page.setViewportSize({ width: 390, height: 844 });
  const mobileCard = page
    .locator('ul.mobile-card-list li.mobile-card')
    .filter({ hasText: cardName });
  await expect(mobileCard).toBeVisible();
  const mobileEdit = mobileCard.getByRole('button', {
    name: `Edit card ${accessibleName}`,
    exact: true,
  });
  await expect(mobileEdit).toBeVisible();
  expect((await mobileEdit.boundingBox())?.height ?? 0).toBeGreaterThanOrEqual(40);
  await mobileEdit.click();
  dialog = page.getByRole('dialog', { name: 'Edit credit card' });
  await expect(dialog.locator('#cc-limit')).toHaveValue('250000');
  await expect(dialog.locator('#cc-due-day')).toHaveValue('20');
  await expect(dialog.locator('#cc-notes')).toHaveValue('Updated notes');
  await dialog.locator('#cc-limit').fill('300000');
  await dialog.locator('#cc-due-day').fill('25');
  await dialog.locator('#cc-notes').fill('Mobile notes');
  await dialog.getByRole('button', { name: 'Save changes' }).click();
  await expect(dialog).toHaveCount(0);
  await expect(
    page.getByRole('status').filter({ hasText: `${cardName} updated.` }),
  ).toBeVisible();
  await expect(mobileCard).toContainText(formatInrSummaryForE2e(30_000_000));
  await expect(mobileCard).toContainText('Due day 25');
  await expect(mobileEdit).toBeFocused();
  await assertNoHorizontalOverflow(page, 'edit card all cards mobile');
  const cardsAfterMobileSave = await apiGetJson<
    Array<CardRow & { credit_limit_paise: number | null; due_day: number; statement_day: number | null; notes: string | null }>
  >(page, '/api/v1/credit-cards');
  const savedCard = cardsAfterMobileSave.find((item) => item.id === card.id);
  expect(savedCard?.credit_limit_paise).toBe(30_000_000);
  expect(savedCard?.statement_day).toBe(7);
  expect(savedCard?.due_day).toBe(25);
  expect(savedCard?.notes).toBe('Mobile notes');

  await page.setViewportSize({ width: 1440, height: 900 });
  await page.getByRole('button', { name: /^Closed \(/ }).click();
  const closedRegion = page.getByRole('region', { name: 'Closed credit cards' });
  const closedRow = closedRegion.locator('tbody tr').filter({ hasText: closedName });
  const closedEdit = closedRow.getByRole('button', {
    name: `Edit card ${closedName}`,
    exact: true,
  });
  await expect(closedEdit).toBeVisible();
  expect((await closedEdit.boundingBox())?.height ?? 0).toBeGreaterThanOrEqual(40);
  await closedEdit.click();
  dialog = page.getByRole('dialog', { name: 'Edit credit card' });
  await expect(dialog.locator('#cc-status')).toHaveValue('closed');
  await dialog.getByRole('button', { name: 'Cancel' }).click();
  await expect(dialog).toHaveCount(0);
  await expect(closedEdit).toBeFocused();
  await assertNoHorizontalOverflow(page, 'edit card closed desktop');

  await page.setViewportSize({ width: 390, height: 844 });
  const mobileClosedCard = page
    .locator('ul.mobile-card-list li.mobile-card')
    .filter({ hasText: closedName });
  const mobileClosedEdit = mobileClosedCard.getByRole('button', {
    name: `Edit card ${closedName}`,
    exact: true,
  });
  await expect(mobileClosedEdit).toBeVisible();
  expect((await mobileClosedEdit.boundingBox())?.height ?? 0).toBeGreaterThanOrEqual(40);
  await mobileClosedEdit.click();
  dialog = page.getByRole('dialog', { name: 'Edit credit card' });
  await expect(dialog.locator('#cc-status')).toHaveValue('closed');
  await page.keyboard.press('Escape');
  await expect(dialog).toHaveCount(0);
  await expect(mobileClosedEdit).toBeFocused();
  await assertNoHorizontalOverflow(page, 'edit card closed mobile');
});

test('edit card from the stats modal updates details and restores focus on desktop and mobile', async ({
  page,
}) => {
  await page.goto('/credit-cards');
  const suffix = uniqueSuffix();
  const cardName = `CC Stats Edit ${suffix}`;
  const accessibleName = `${cardName}, ending in 9901`;
  const card = await createCard(page, {
    name: cardName,
    issuer: 'ICICI Bank',
    last4: '9901',
    owner: E2E_NAME,
    credit_limit_paise: 10_000_000,
    statement_day: 5,
    due_day: 12,
    notes: 'Stats initial notes',
  });
  await page.reload();

  await page.getByRole('button', { name: /^All cards \(/ }).click();
  const allCardsRegion = page.getByRole('region', { name: 'All active credit cards' });
  const row = allCardsRegion.locator('tbody tr').filter({ hasText: cardName });
  const statsTrigger = row.getByRole('button', {
    name: accessibleName,
    exact: true,
  });
  await statsTrigger.click();
  let statsDialog = page.getByRole('dialog', { name: accessibleName });
  await expect(statsDialog).toBeVisible();
  const statsEdit = statsDialog.getByRole('button', {
    name: `Edit card ${accessibleName}`,
    exact: true,
  });
  await expect(statsEdit).toBeVisible();
  expect((await statsEdit.boundingBox())?.height ?? 0).toBeGreaterThanOrEqual(40);
  await statsEdit.click();
  await expect(statsDialog).toHaveCount(0);
  let editDialog = page.getByRole('dialog', { name: 'Edit credit card' });
  await expect(editDialog).toBeVisible();
  await expect(editDialog.locator('#cc-limit')).toHaveValue('100000');
  await expect(editDialog.locator('#cc-due-day')).toHaveValue('12');
  await expect(editDialog.locator('#cc-notes')).toHaveValue('Stats initial notes');
  await editDialog.getByRole('button', { name: 'Cancel' }).click();
  await expect(editDialog).toHaveCount(0);
  await expect(statsDialog).toHaveCount(0);
  await expect(statsTrigger).toBeFocused();

  await statsTrigger.click();
  statsDialog = page.getByRole('dialog', { name: accessibleName });
  await statsDialog
    .getByRole('button', { name: `Edit card ${accessibleName}`, exact: true })
    .click();
  editDialog = page.getByRole('dialog', { name: 'Edit credit card' });
  await expect(editDialog).toBeVisible();
  await page.keyboard.press('Escape');
  await expect(editDialog).toHaveCount(0);
  await expect(statsDialog).toHaveCount(0);
  await expect(statsTrigger).toBeFocused();

  await statsTrigger.click();
  statsDialog = page.getByRole('dialog', { name: accessibleName });
  await statsDialog
    .getByRole('button', { name: `Edit card ${accessibleName}`, exact: true })
    .click();
  editDialog = page.getByRole('dialog', { name: 'Edit credit card' });
  await editDialog.locator('#cc-limit').fill('250000');
  await editDialog.locator('#cc-due-day').fill('20');
  await editDialog.locator('#cc-notes').fill('Stats updated notes');
  await editDialog.getByRole('button', { name: 'Save changes' }).click();
  await expect(editDialog).toHaveCount(0);
  await expect(statsDialog).toHaveCount(0);
  await expect(
    page.getByRole('status').filter({ hasText: `${cardName} updated.` }),
  ).toBeVisible();
  await expect(statsTrigger).toBeFocused();
  await expect(row).toContainText(formatInrSummaryForE2e(25_000_000));
  await expect(row).toContainText('5 / 20');

  await statsTrigger.click();
  statsDialog = page.getByRole('dialog', { name: accessibleName });
  await statsDialog.getByRole('tab', { name: 'Card details' }).click();
  const desktopDetails = statsDialog.locator('.cc-stats-panel:not([hidden])');
  await expect(desktopDetails).toContainText(formatInr(25_000_000));
  await expect(
    desktopDetails.locator('.cc-detail-item').filter({ hasText: 'Due day' }),
  ).toContainText('20');
  await expect(desktopDetails).toContainText('Stats updated notes');
  await page.keyboard.press('Escape');
  await expect(statsDialog).toHaveCount(0);
  await expect(statsTrigger).toBeFocused();
  await assertNoHorizontalOverflow(page, 'stats edit desktop');

  await page.setViewportSize({ width: 390, height: 844 });
  const mobileCard = page
    .locator('ul.mobile-card-list li.mobile-card')
    .filter({ hasText: cardName });
  await expect(mobileCard).toBeVisible();
  const mobileStatsTrigger = mobileCard.getByRole('button', {
    name: accessibleName,
    exact: true,
  });
  await mobileStatsTrigger.click();
  let mobileStatsDialog = page.getByRole('dialog', { name: accessibleName });
  await expect(mobileStatsDialog).toBeVisible();
  const mobileStatsEdit = mobileStatsDialog.getByRole('button', {
    name: `Edit card ${accessibleName}`,
    exact: true,
  });
  await expect(mobileStatsEdit).toBeVisible();
  expect((await mobileStatsEdit.boundingBox())?.height ?? 0).toBeGreaterThanOrEqual(40);
  await assertNoHorizontalOverflow(page, 'stats edit modal mobile');
  await mobileStatsEdit.click();
  await expect(mobileStatsDialog).toHaveCount(0);
  editDialog = page.getByRole('dialog', { name: 'Edit credit card' });
  await expect(editDialog).toBeVisible();
  await editDialog.getByRole('button', { name: 'Cancel' }).click();
  await expect(editDialog).toHaveCount(0);
  await expect(mobileStatsDialog).toHaveCount(0);
  await expect(mobileStatsTrigger).toBeFocused();

  await mobileStatsTrigger.click();
  mobileStatsDialog = page.getByRole('dialog', { name: accessibleName });
  await mobileStatsDialog
    .getByRole('button', { name: `Edit card ${accessibleName}`, exact: true })
    .click();
  editDialog = page.getByRole('dialog', { name: 'Edit credit card' });
  await expect(editDialog.locator('#cc-limit')).toHaveValue('250000');
  await expect(editDialog.locator('#cc-due-day')).toHaveValue('20');
  await editDialog.locator('#cc-limit').fill('400000');
  await editDialog.locator('#cc-due-day').fill('28');
  await editDialog.locator('#cc-notes').fill('Mobile stats notes');
  await editDialog.getByRole('button', { name: 'Save changes' }).click();
  await expect(editDialog).toHaveCount(0);
  await expect(
    page.getByRole('status').filter({ hasText: `${cardName} updated.` }),
  ).toBeVisible();
  await expect(mobileStatsTrigger).toBeFocused();
  await expect(mobileCard).toContainText(formatInrSummaryForE2e(40_000_000));
  await expect(mobileCard).toContainText('Due day 28');
  await assertNoHorizontalOverflow(page, 'stats edit mobile updated');

  await mobileStatsTrigger.click();
  mobileStatsDialog = page.getByRole('dialog', { name: accessibleName });
  await mobileStatsDialog.getByRole('tab', { name: 'Card details' }).click();
  const mobileDetails = mobileStatsDialog.locator('.cc-stats-panel:not([hidden])');
  await expect(mobileDetails).toContainText(formatInr(40_000_000));
  await expect(mobileDetails).toContainText('Mobile stats notes');
  await page.keyboard.press('Escape');
  await expect(mobileStatsDialog).toHaveCount(0);
  await expect(mobileStatsTrigger).toBeFocused();
  const cardsAfterEdit = await apiGetJson<
    Array<CardRow & { credit_limit_paise: number | null; due_day: number; notes: string | null }>
  >(page, '/api/v1/credit-cards');
  const savedCard = cardsAfterEdit.find((item) => item.id === card.id);
  expect(savedCard?.credit_limit_paise).toBe(40_000_000);
  expect(savedCard?.due_day).toBe(28);
  expect(savedCard?.notes).toBe('Mobile stats notes');
});

test('card edit status changes and stats waiver removal restore focus after refresh', async ({
  page,
}) => {
  await page.goto('/credit-cards');
  const suffix = uniqueSuffix();
  const cardName = `CC Edit Focus ${suffix}`;
  await createCard(page, {
    name: cardName,
    issuer: 'Focus Bank',
    owner: E2E_NAME,
    due_day: 11,
    annual_fee_paise: 200_000,
    fee_waiver_spend_paise: 1_000_000,
    fee_renewal_month: 3,
  });
  await page.reload();

  await page.getByRole('button', { name: /^All cards \(/ }).click();
  const allCardsRegion = page.getByRole('region', { name: 'All active credit cards' });
  const activeRow = allCardsRegion.locator('tbody tr').filter({ hasText: cardName });
  await activeRow
    .getByRole('button', { name: `Edit card ${cardName}`, exact: true })
    .click();
  let dialog = page.getByRole('dialog', { name: 'Edit credit card' });
  await dialog.locator('#cc-status').selectOption('closed');
  await dialog.getByRole('button', { name: 'Save changes' }).click();
  await expect(dialog).toHaveCount(0);
  await expect(page.getByRole('status').filter({ hasText: `${cardName} updated.` })).toBeVisible();
  await expect(activeRow).toHaveCount(0);
  await expect(page.getByRole('button', { name: 'Add card', exact: true })).toBeFocused();

  await page.getByRole('button', { name: /^Closed \(/ }).click();
  const closedRegion = page.getByRole('region', { name: 'Closed credit cards' });
  const closedRow = closedRegion.locator('tbody tr').filter({ hasText: cardName });
  await closedRow
    .getByRole('button', { name: `Edit card ${cardName}`, exact: true })
    .click();
  dialog = page.getByRole('dialog', { name: 'Edit credit card' });
  await expect(dialog.locator('#cc-status')).toHaveValue('closed');
  await dialog.locator('#cc-status').selectOption('active');
  await dialog.getByRole('button', { name: 'Save changes' }).click();
  await expect(dialog).toHaveCount(0);
  await expect(closedRow).toHaveCount(0);
  await expect(page.getByRole('button', { name: 'Add card', exact: true })).toBeFocused();

  await page.getByRole('button', { name: /^Fee waivers \(/ }).click();
  const waiverRegion = page.getByRole('region', { name: 'Annual fee waiver progress' });
  const waiverRow = waiverRegion.locator('tbody tr').filter({ hasText: cardName });
  await expect(waiverRow).toBeVisible();
  await waiverRow.getByRole('button', { name: cardName, exact: true }).click();
  const statsDialog = page.getByRole('dialog', { name: cardName });
  await expect(statsDialog).toBeVisible();
  await statsDialog
    .getByRole('button', { name: `Edit card ${cardName}`, exact: true })
    .click();
  dialog = page.getByRole('dialog', { name: 'Edit credit card' });
  await dialog.locator('#cc-annual-fee').fill('');
  await dialog.locator('#cc-waiver-spend').fill('');
  await dialog.getByRole('button', { name: 'Save changes' }).click();
  await expect(dialog).toHaveCount(0);
  await expect(page.getByRole('status').filter({ hasText: `${cardName} updated.` })).toBeVisible();
  await expect(waiverRow).toHaveCount(0);
  await expect(page.getByRole('button', { name: 'Add card', exact: true })).toBeFocused();
});

test('closed card stats history and totals stop at the closure month', async ({ page }) => {
  await page.goto('/credit-cards');
  const today = await browserToday(page);
  const billingMonth = today.slice(0, 7);
  const nextMonth = shiftMonthKey(billingMonth, 1);
  const suffix = uniqueSuffix();
  const cardName = `Closed Cutoff ${suffix}`;
  const card = await createCard(page, {
    name: cardName,
    issuer: 'Closure Bank',
    owner: E2E_NAME,
    due_day: 9,
    statement_day: 4,
  });
  await upsertBill(page, card.id, billingMonth, {
    statement_date: `${billingMonth}-04`,
    due_date: addDaysIso(today, 5),
    statement_amount_paise: 300_000,
    paid_amount_paise: 300_000,
    paid_on: today,
    status: 'paid',
  });
  await apiJson(page, 'PATCH', `/api/v1/credit-cards/${card.id}`, { status: 'closed' });
  await upsertBill(page, card.id, nextMonth, {
    statement_date: `${nextMonth}-04`,
    due_date: addDaysIso(today, 36),
    statement_amount_paise: 500_000,
    status: 'unpaid',
  });

  await page.reload();
  await page.getByRole('button', { name: /^Closed \(/ }).click();
  const closedRegion = page.getByRole('region', { name: 'Closed credit cards' });
  const closedRow = closedRegion.locator('tbody tr').filter({ hasText: cardName });
  const closedLabel = `Closed ${shortDate(today)}`;
  await expect(closedRow).toBeVisible();
  await expect(closedRow).toContainText(closedLabel);
  await closedRow
    .getByRole('button', { name: cardName, exact: true })
    .click();
  const dialog = page.getByRole('dialog', { name: cardName });
  await expect(dialog).toBeVisible();
  await expect(dialog.locator('.sheet-head-subtitle')).toContainText(closedLabel);
  const totalBilled = dialog.locator('.cc-stats-total');
  await expect(totalBilled).toContainText(formatInr(300_000));
  await expect(totalBilled).not.toContainText(formatInr(500_000));
  const historyRows = dialog.locator('.cc-history-table tbody tr');
  await expect(historyRows).toHaveCount(1);
  await expect(historyRows.nth(0)).toContainText(shortMonth(billingMonth));
  await expect(dialog).not.toContainText(shortMonth(nextMonth));
  await expect(dialog).toContainText(`History ends at ${closedLabel}.`);
  await page.keyboard.press('Escape');

  await page.setViewportSize({ width: 390, height: 844 });
  const mobileRow = page
    .locator('ul.mobile-card-list li.mobile-card')
    .filter({ hasText: cardName });
  await expect(mobileRow).toBeVisible();
  await expect(mobileRow).toContainText(E2E_NAME);
  await mobileRow.getByRole('button', { name: cardName, exact: true }).click();
  const mobileDialog = page.getByRole('dialog', { name: cardName });
  await expect(mobileDialog).toBeVisible();
  const mobileHistoryRows = mobileDialog.locator('.cc-history-list li');
  await expect(mobileHistoryRows).toHaveCount(1);
  await expect(mobileHistoryRows.nth(0)).toContainText(formatInr(300_000));
  await expect(mobileDialog).not.toContainText(formatInr(500_000));
  await expect(mobileDialog).toContainText(`History ends at ${closedLabel}.`);
  await assertNoHorizontalOverflow(page, 'closed card stats mobile');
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
  await page.locator('.exp-head-add').click();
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

test('carry-over unpaid bills stay visible, counted, actionable and in utilization', async ({
  page,
}) => {
  await page.goto('/credit-cards');
  const today = await browserToday(page);
  const billingMonth = today.slice(0, 7);
  const previousMonth = shiftMonthKey(billingMonth, -1);
  const earlierMonth = shiftMonthKey(billingMonth, -2);
  const suffix = uniqueSuffix();
  const prefix = `CC Carry ${suffix}`;
  const cardA = await createCard(page, {
    name: `${prefix} Alpha`,
    issuer: 'Example Bank',
    due_day: 20,
    statement_day: 5,
    credit_limit_paise: 10_000_000,
  });
  const cardB = await createCard(page, {
    name: `${prefix} Bravo`,
    issuer: 'Example Bank',
    due_day: 20,
    statement_day: 5,
    credit_limit_paise: 10_000_000,
  });

  await upsertBill(page, cardA.id, earlierMonth, {
    statement_date: `${earlierMonth}-05`,
    due_date: `${earlierMonth}-20`,
    statement_amount_paise: 30_000,
    paid_amount_paise: 30_000,
    paid_on: today,
    status: 'paid',
  });
  await upsertBill(page, cardA.id, previousMonth, {
    statement_date: `${previousMonth}-05`,
    due_date: `${previousMonth}-20`,
    statement_amount_paise: 452_000,
    status: 'unpaid',
  });
  await upsertBill(page, cardB.id, earlierMonth, {
    statement_date: `${earlierMonth}-05`,
    due_date: `${earlierMonth}-20`,
    statement_amount_paise: 200_000,
    paid_amount_paise: 50_000,
    status: 'partial',
  });
  await upsertBill(page, cardA.id, billingMonth, {
    statement_date: `${billingMonth}-05`,
    due_date: addDaysIso(today, 5),
    statement_amount_paise: 100_000,
    status: 'unpaid',
  });
  await upsertBill(page, cardB.id, billingMonth, {
    statement_date: `${billingMonth}-05`,
    due_date: `${billingMonth}-20`,
    statement_amount_paise: 80_000,
    paid_amount_paise: 80_000,
    paid_on: today,
    status: 'paid',
  });

  await page.reload();
  const table = page.locator('table.cc-bills-table');
  await expect(table).toBeVisible();
  const rowFor = (token: string) =>
    table.locator('tbody tr').filter({ hasText: `${prefix} ${token}` });
  const priorRow = rowFor('Alpha').filter({
    hasText: `Carried over from ${shortMonth(previousMonth)}`,
  });
  await expect(priorRow).toBeVisible();
  await expect(priorRow).toContainText(formatInr(452_000));
  await expect(priorRow).toContainText('Overdue');
  const partialRow = rowFor('Bravo').filter({
    hasText: `Carried over from ${shortMonth(earlierMonth)}`,
  });
  await expect(partialRow).toBeVisible();
  await expect(partialRow).toContainText(formatInr(200_000));
  await expect(partialRow).toContainText(`Paid ${formatInr(50_000)}`);
  await expect(priorRow).toHaveCount(1);

  const cards = await apiGetJson<ApiCreditCard[]>(page, '/api/v1/credit-cards');
  const bills = await apiGetJson<ApiCreditCardBill[]>(page, '/api/v1/credit-card-bills');
  const carried = bills.filter(
    (bill) =>
      bill.billing_month < billingMonth &&
      bill.status !== 'paid' &&
      unpaidPaise(bill) > 0,
  );
  const carriedTotal = carried.reduce((sum, bill) => sum + unpaidPaise(bill), 0);
  const notice = page.locator('.cc-carryover-notice');
  await expect(notice).toBeVisible();
  await expect(notice).toContainText(formatInrSummaryForE2e(carriedTotal));
  await expect(notice).toContainText(shortMonth(previousMonth));
  const displayedBills = bills.filter((bill) => bill.billing_month <= billingMonth);
  const expectedPending = displayedBills.filter((bill) => unpaidPaise(bill) > 0).length;
  const expectedUnpaid = displayedBills.reduce((sum, bill) => sum + unpaidPaise(bill), 0);
  expect(carried.length).toBeGreaterThanOrEqual(2);

  const summary = page.getByRole('group', { name: 'Credit card summary' });
  const unpaidTile = summary.locator('.stat-card').filter({ hasText: 'Unpaid bills' });
  await expect(unpaidTile).toContainText(formatInrSummaryForE2e(expectedUnpaid));
  await expect(unpaidTile).toContainText(`${expectedPending} bills pending`);
  await expect(
    page.getByRole('button', { name: `Bills due (${expectedPending})` }),
  ).toBeVisible();
  await expect(unpaidTile).toContainText(`${carried.length} carried over`);

  const activeCards = cards.filter((card) => card.status === 'active');
  const totalLimit = activeCards.reduce(
    (sum, card) => sum + (card.credit_limit_paise ?? 0),
    0,
  );
  const limitedIds = new Set(
    activeCards
      .filter((card) => (card.credit_limit_paise ?? 0) > 0)
      .map((card) => card.id),
  );
  const outstandingLimited = bills
    .filter((bill) => limitedIds.has(bill.credit_card_id) && bill.billing_month <= billingMonth)
    .reduce((sum, bill) => sum + unpaidPaise(bill), 0);
  const expectedUtil = `${((outstandingLimited / totalLimit) * 100).toFixed(1)}%`;
  const utilizationTile = summary.locator('.stat-card').filter({ hasText: 'Utilization' });
  await expect(utilizationTile).toContainText(expectedUtil);
  await expect(utilizationTile).toContainText('All outstanding');

  // Carried-over bill is actionable: mark it paid and it leaves the carry-over list.
  await priorRow.getByRole('button', { name: 'Mark paid' }).click();
  const payDialog = page.getByRole('dialog', { name: `Mark paid: ${cardA.name}` });
  await expect(payDialog).toBeVisible();
  await expect(payDialog).toContainText(`Billing month ${fullMonth(previousMonth)}`);
  await payDialog.getByRole('button', { name: 'Confirm payment' }).click();
  await expect(payDialog).toHaveCount(0);
  await expect(
    page.getByRole('status').filter({ hasText: `${cardA.name} (${fullMonth(previousMonth)}) marked paid.` }),
  ).toBeVisible();
  const billsAfter = await apiGetJson<ApiCreditCardBill[]>(page, '/api/v1/credit-card-bills');
  const paidBill = billsAfter.find(
    (bill) => bill.credit_card_id === cardA.id && bill.billing_month === previousMonth,
  );
  expect(paidBill?.status).toBe('paid');
  await expect(
    table
      .locator('tbody tr')
      .filter({ hasText: cardA.name })
      .filter({ hasText: `Carried over from ${shortMonth(previousMonth)}` }),
  ).toHaveCount(0);

  // Mobile shows the remaining carry-over row with the source month in its meta.
  await page.setViewportSize({ width: 390, height: 844 });
  const mobileList = page.locator('ul.mobile-card-list');
  await expect(mobileList).toBeVisible();
  const mobilePartial = mobileList
    .locator('li.mobile-card')
    .filter({ hasText: cardB.name })
    .filter({ hasText: `Carried over from ${shortMonth(earlierMonth)}` });
  await expect(mobilePartial).toBeVisible();
  await expect(mobilePartial).toContainText(formatInr(200_000));
  await assertNoHorizontalOverflow(page, 'credit cards carry-over mobile');
});

function formatInrSummaryForE2e(paise: number): string {
  const rupees = Math.floor((Math.abs(Math.trunc(paise)) + 50) / 100);
  const sign = paise < 0 && rupees !== 0 ? '-' : '';
  const digits = String(rupees);
  if (digits.length <= 3) return `${sign}₹${digits}`;
  const head = digits.slice(0, -3);
  const tail = digits.slice(-3);
  const groups: string[] = [];
  let rest = head;
  while (rest.length > 0) {
    groups.push(rest.slice(-2));
    rest = rest.slice(0, -2);
  }
  groups.reverse();
  return `${sign}₹${[...groups, tail].join(',')}`;
}

test('stats modal has tabs, history, details, focus, keyboard and mobile layout', async ({
  page,
}) => {
  await page.goto('/credit-cards');
  const today = await browserToday(page);
  const billingMonth = today.slice(0, 7);
  const previousMonth = shiftMonthKey(billingMonth, -1);
  const lastYearMonth = shiftMonthKey(billingMonth, -12);
  const suffix = uniqueSuffix();
  const cardName = `CC Stats ${suffix}`;
  const accessibleName = `${cardName}, ending in 4821`;
  const selectedYear = billingMonth.slice(0, 4);
  const fixtureBills = [
    { month: lastYearMonth, statementPaise: 300_000 },
    { month: previousMonth, statementPaise: 300_000 },
    { month: billingMonth, statementPaise: 600_000 },
  ];
  const expectedYtdPaise = fixtureBills
    .filter(
      (bill) => bill.month.startsWith(selectedYear) && bill.month <= billingMonth,
    )
    .reduce((sum, bill) => sum + bill.statementPaise, 0);
  const card = await createCard(page, {
    name: cardName,
    issuer: 'HDFC Bank',
    last4: '4821',
    owner: E2E_NAME,
    credit_limit_paise: 10_000_000,
    statement_day: 5,
    due_day: 12,
    annual_fee_paise: 500_000,
    fee_waiver_spend_paise: 1_000_000,
    fee_renewal_month: 8,
    statement_password: 'secret123',
    notes: 'Rewards card notes',
  });
  const emptyCardName = `CC Empty ${suffix}`;
  await createCard(page, {
    name: emptyCardName,
    issuer: 'Example Bank',
    owner: E2E_NAME,
    due_day: 7,
  });

  await upsertBill(page, card.id, lastYearMonth, {
    statement_date: `${lastYearMonth}-05`,
    due_date: `${lastYearMonth}-20`,
    statement_amount_paise: 300_000,
    paid_amount_paise: 300_000,
    paid_on: today,
    status: 'paid',
  });
  await upsertBill(page, card.id, previousMonth, {
    statement_date: `${previousMonth}-05`,
    due_date: `${previousMonth}-20`,
    statement_amount_paise: 300_000,
    paid_amount_paise: 150_000,
    status: 'partial',
  });
  await upsertBill(page, card.id, billingMonth, {
    statement_date: `${billingMonth}-05`,
    due_date: addDaysIso(today, 10),
    statement_amount_paise: 600_000,
    status: 'unpaid',
  });

  await page.reload();
  const table = page.locator('table.cc-bills-table');
  await expect(table).toBeVisible();
  const row = table
    .locator('tbody tr')
    .filter({ hasText: cardName })
    .filter({ hasNotText: 'Carried over' });
  const nameButton = row.getByRole('button', { name: accessibleName, exact: true });
  await expect(nameButton).toBeVisible();
  await expect(nameButton).toContainText('••4821');
  const statsButton = nameButton;

  await row.getByRole('button', { name: `Actions for ${cardName}` }).click();
  await expect(page.getByRole('menuitem', { name: 'View stats' })).toBeVisible();
  await page.keyboard.press('Escape');

  await statsButton.click();
  const dialog = page.getByRole('dialog', { name: accessibleName });
  await expect(dialog).toBeVisible();
  await expect(
    dialog.getByRole('heading', { name: accessibleName }),
  ).toBeFocused();
  // Shift+Tab from the initially focused heading must stay inside the dialog.
  await page.keyboard.press('Shift+Tab');
  expect(
    await dialog.evaluate((element) => element.contains(document.activeElement)),
  ).toBe(true);
  await page.keyboard.press('Tab');
  expect(
    await dialog.evaluate((element) => element.contains(document.activeElement)),
  ).toBe(true);
  const dialogBox = await dialog.boundingBox();
  expect(dialogBox?.width ?? 0).toBeGreaterThanOrEqual(640);
  expect(dialogBox?.width ?? 0).toBeLessThanOrEqual(721);
  expect(dialogBox?.height ?? 0).toBeLessThanOrEqual(801);
  const subtitle = dialog.locator('.sheet-head-subtitle');
  await expect(subtitle).toContainText('Active');
  await expect(subtitle).toContainText(`Owner: ${E2E_NAME}`);
  await expect(subtitle).toContainText('HDFC Bank');

  const tabs = dialog.getByRole('tablist', { name: 'Card stats sections' });
  const historyTab = tabs.getByRole('tab', { name: 'Spending history' });
  const detailsTab = tabs.getByRole('tab', { name: 'Card details' });
  await expect(historyTab).toHaveAttribute('aria-selected', 'true');
  await expect(detailsTab).toHaveAttribute('aria-selected', 'false');
  await expect(historyTab).toHaveAttribute('tabindex', '0');
  await expect(detailsTab).toHaveAttribute('tabindex', '-1');
  await expect(historyTab).toHaveAttribute('aria-controls', /.+/);

  const totalBilled = dialog.locator('.cc-stats-total');
  await expect(totalBilled).toContainText('Total billed');
  await expect(totalBilled).toContainText(formatInr(1_200_000));
  await expect(totalBilled).toContainText('Sum of monthly statement amounts across 3 bills');
  const statItem = (label: string) =>
    dialog
      .locator('.cc-stats-item')
      .filter({ hasText: new RegExp(`^${label.replace(/[.*+?^${}()|[\]\\]/g, '\\$&')}`) });
  await expect(statItem(`YTD ${selectedYear}`)).toContainText(
    formatInr(expectedYtdPaise),
  );
  await expect(statItem('Average statement')).toContainText(formatInr(400_000));
  await expect(statItem('Paid')).toContainText(formatInr(450_000));
  await expect(statItem('Outstanding')).toContainText(formatInr(750_000));
  await expect(statItem('Splits')).toContainText(formatInr(0));
  await expect(statItem('Own pocket')).toContainText(formatInr(1_200_000));

  const historyRows = dialog.locator('.cc-history-table tbody tr');
  await expect(historyRows).toHaveCount(3);
  await expect(historyRows.nth(0)).toContainText(shortMonth(billingMonth));
  await expect(historyRows.nth(0)).toContainText(formatInr(600_000));
  await expect(historyRows.nth(0)).toContainText('Unpaid');
  await expect(historyRows.nth(1)).toContainText(shortMonth(previousMonth));
  await expect(historyRows.nth(1)).toContainText('Overdue');
  await expect(historyRows.nth(1)).toContainText(`Paid ${formatInr(150_000)}`);
  await expect(historyRows.nth(2)).toContainText(shortMonth(lastYearMonth));
  await expect(historyRows.nth(2)).toContainText('Paid');

  // Selecting a month updates the page billing month and closes the modal.
  await historyRows
    .nth(1)
    .getByRole('button', { name: `View ${fullMonth(previousMonth)} bill` })
    .click();
  await expect(dialog).toHaveCount(0);
  await expect(page.getByRole('combobox', { name: 'Billing month' })).toHaveValue(previousMonth.slice(5, 7));
  await expect(page.getByRole('combobox', { name: 'Billing year' })).toHaveValue(previousMonth.slice(0, 4));
  const selectedMonthTrigger = table
    .locator('tbody tr')
    .filter({ hasText: cardName })
    .filter({ hasNotText: 'Carried over' })
    .getByRole('button', { name: accessibleName, exact: true });
  await expect(selectedMonthTrigger).toBeVisible();
  await expect(selectedMonthTrigger).toBeFocused();
  await page.getByRole('button', { name: 'Next month' }).click();
  await expect(page.getByRole('combobox', { name: 'Billing month' })).toHaveValue(billingMonth.slice(5, 7));
  await expect(page.getByRole('combobox', { name: 'Billing year' })).toHaveValue(billingMonth.slice(0, 4));

  // Keyboard tabs: roving tabindex, arrow/Home/End and tab scroll reset.
  await statsButton.click();
  await expect(dialog).toBeVisible();
  await expect(historyTab).toHaveAttribute('aria-selected', 'true');
  await historyTab.focus();
  await page.keyboard.press('ArrowRight');
  await expect(detailsTab).toBeFocused();
  await expect(detailsTab).toHaveAttribute('aria-selected', 'true');
  await expect(historyTab).toHaveAttribute('tabindex', '-1');
  await page.keyboard.press('Home');
  await expect(historyTab).toBeFocused();
  await expect(historyTab).toHaveAttribute('aria-selected', 'true');
  await page.keyboard.press('End');
  await expect(detailsTab).toBeFocused();
  await expect(detailsTab).toHaveAttribute('aria-selected', 'true');
  await dialog.locator('.sheet-stats-body').evaluate((element) => {
    element.scrollTop = 120;
  });
  await historyTab.click();
  await expect(historyTab).toHaveAttribute('aria-selected', 'true');
  expect(
    await dialog.locator('.sheet-stats-body').evaluate((element) => element.scrollTop),
  ).toBe(0);

  await detailsTab.click();
  const detailsPanel = dialog.locator('.cc-stats-panel:not([hidden])');
  await expect(detailsPanel).toContainText('HDFC Bank');
  await expect(detailsPanel).toContainText(E2E_NAME);
  await expect(detailsPanel).toContainText('Active');
  await expect(detailsPanel).toContainText(formatInr(10_000_000));
  await expect(detailsPanel).toContainText('Statement day');
  await expect(detailsPanel).toContainText('Due day');
  await expect(detailsPanel).toContainText(formatInr(500_000));
  const renewalYear =
    Number(billingMonth.slice(0, 4)) + (8 < Number(billingMonth.slice(5, 7)) ? 1 : 0);
  await expect(detailsPanel).toContainText(`August ${renewalYear}`);
  await expect(detailsPanel).toContainText(formatInr(1_000_000));
  await expect(detailsPanel).toContainText('Rewards card notes');
  await expect(dialog).not.toContainText('PDF password');
  await assertNoHorizontalOverflow(page, 'stats modal desktop');
  await page.keyboard.press('Escape');
  await expect(dialog).toHaveCount(0);
  await expect(statsButton).toBeFocused();

  // Reopening resets the tab to Spending history.
  await statsButton.click();
  await expect(dialog).toBeVisible();
  await expect(
    dialog.getByRole('tab', { name: 'Spending history' }),
  ).toHaveAttribute('aria-selected', 'true');
  await page.keyboard.press('Escape');

  // Zero-bill active card shows a focused empty state with Enter bill.
  await page.getByRole('button', { name: /^All cards \(/ }).click();
  const allCardsRegion = page.getByRole('region', { name: 'All active credit cards' });
  const emptyRow = allCardsRegion.locator('tbody tr').filter({ hasText: emptyCardName });
  await emptyRow
    .getByRole('button', { name: emptyCardName, exact: true })
    .click();
  const emptyDialog = page.getByRole('dialog', { name: emptyCardName });
  await expect(emptyDialog).toBeVisible();
  await expect(emptyDialog).toContainText('No bills recorded yet');
  await emptyDialog.getByRole('button', { name: 'Enter bill' }).click();
  await expect(page.getByRole('dialog', { name: `Enter bill: ${emptyCardName}` })).toBeVisible();
  await page.keyboard.press('Escape');

  // Mobile: four page tabs on one row, full-height stats dialog and reset state.
  await page.setViewportSize({ width: 390, height: 844 });
  await page.getByRole('button', { name: /^Bills \(/ }).click();
  const pageTabs = page.locator('.cc-tabs .tab');
  const pageTabBoxes = await pageTabs.evaluateAll((nodes) =>
    nodes.map((node) => {
      const rect = node.getBoundingClientRect();
      return { y: Math.round(rect.top), width: rect.width };
    }),
  );
  expect(pageTabBoxes.length).toBe(4);
  expect(new Set(pageTabBoxes.map((box) => box.y)).size).toBe(1);
  const tabsScroll = await page.locator('.cc-tabs').evaluate((element) => ({
    scrollWidth: element.scrollWidth,
    clientWidth: element.clientWidth,
  }));
  expect(tabsScroll.scrollWidth).toBeLessThanOrEqual(tabsScroll.clientWidth + 1);

  const mobileList = page.locator('ul.mobile-card-list');
  const mobileRow = mobileList
    .locator('li.mobile-card')
    .filter({ hasText: cardName })
    .filter({ hasNotText: 'Carried over' });
  await expect(mobileRow).toBeVisible();
  await expect(mobileRow).toContainText(formatInr(600_000));
  const mobileStatsButton = mobileRow.getByRole('button', {
    name: accessibleName,
    exact: true,
  });
  await mobileStatsButton.click();
  const mobileDialog = page.getByRole('dialog', { name: accessibleName });
  await expect(mobileDialog).toBeVisible();
  const mobileDialogBox = await mobileDialog.boundingBox();
  expect(mobileDialogBox?.width ?? 0).toBeGreaterThanOrEqual(389);
  expect(mobileDialogBox?.height ?? 0).toBeGreaterThanOrEqual(840);
  const mobileTabBoxes = await mobileDialog
    .getByRole('tab')
    .evaluateAll((nodes) => nodes.map((node) => Math.round(node.getBoundingClientRect().top)));
  expect(mobileTabBoxes.length).toBe(2);
  expect(new Set(mobileTabBoxes).size).toBe(1);
  await expect(
    mobileDialog.getByRole('tab', { name: 'Spending history' }),
  ).toHaveAttribute('aria-selected', 'true');
  const mobileStatsGrid = mobileDialog.locator('.cc-stats-grid');
  const gridColumns = await mobileStatsGrid.evaluate(
    (element) => getComputedStyle(element).gridTemplateColumns.split(' ').length,
  );
  expect(gridColumns).toBe(2);
  const outstandingBox = await mobileDialog
    .locator('.cc-stats-item')
    .filter({ hasText: 'Outstanding' })
    .boundingBox();
  expect(outstandingBox?.y ?? 9999).toBeLessThan(844);
  await expect(mobileDialog.locator('.cc-history-list')).toBeVisible();
  await expect(mobileDialog.locator('.cc-history-table')).toBeHidden();
  const mobileHistoryRows = mobileDialog.locator('.cc-history-list li');
  await expect(mobileHistoryRows).toHaveCount(3);
  await expect(mobileHistoryRows.nth(0)).toContainText(shortMonth(billingMonth));
  await mobileDialog.getByRole('tab', { name: 'Card details' }).click();
  await expect(mobileDialog.locator('.cc-stats-panel:not([hidden])')).toContainText(
    'Rewards card notes',
  );
  await mobileDialog.locator('.sheet-stats-body').evaluate((element) => {
    element.scrollTop = 100;
  });
  await mobileDialog.getByRole('tab', { name: 'Spending history' }).click();
  expect(
    await mobileDialog.locator('.sheet-stats-body').evaluate((element) => element.scrollTop),
  ).toBe(0);
  await assertNoHorizontalOverflow(page, 'stats modal mobile');
  const closeButton = mobileDialog.getByRole('button', { name: 'Close dialog' });
  const closeBox = await closeButton.boundingBox();
  expect(closeBox?.width ?? 0).toBeGreaterThanOrEqual(40);
  expect(closeBox?.height ?? 0).toBeGreaterThanOrEqual(40);
  await closeButton.click();
  await expect(mobileDialog).toHaveCount(0);
  await expect(mobileStatsButton).toBeFocused();

  // Mobile All cards moves password reveal into the row menu and omits redundant Active pill.
  await page.getByRole('button', { name: /^Cards \(/ }).click();
  const mobileCardsList = page.locator('ul.mobile-card-list');
  const mobileCard = mobileCardsList.locator('li.mobile-card').filter({ hasText: cardName });
  await expect(mobileCard).toBeVisible();
  await expect(mobileCard).toContainText(E2E_NAME);
  await expect(mobileCard.locator('.cc-mobile-status .status-pill')).toHaveCount(0);
  await mobileCard.getByRole('button', { name: `Actions for ${cardName}` }).click();
  await page.getByRole('menuitem', { name: 'Reveal PDF password' }).click();
  await expect(mobileCard).toContainText('secret123');
  const hideButton = mobileCard.getByRole('button', {
    name: `Hide PDF password for ${cardName}`,
  });
  await expect(hideButton).toBeVisible();
  await hideButton.click();

  // Mobile sort control includes Urgency default and can reset to it.
  await page.getByRole('button', { name: /^Bills \(/ }).click();
  const billSort = page.locator('#cc-bill-sort');
  await expect(billSort).toBeVisible();
  await expect(billSort).toHaveValue('urgency');
  await expect(billSort.locator('option').first()).toHaveText('Urgency (default)');
  await billSort.selectOption('due:desc');
  await expect(page.getByRole('button', { name: 'Clear sort' })).toBeVisible();
  await page.getByRole('button', { name: 'Clear sort' }).click();
  await expect(billSort).toHaveValue('urgency');
  await assertNoHorizontalOverflow(page, 'credit cards mobile sorting');
});

test('zero-card empty state hides zero tiles and tabs without claiming bills are paid', async ({
  page,
}) => {
  await page.route('**/api/v1/credit-cards', async (route) => {
    if (route.request().method() === 'GET') {
      await route.fulfill({
        status: 200,
        contentType: 'application/json',
        body: '[]',
      });
      return;
    }
    await route.continue();
  });
  await page.route('**/api/v1/credit-card-bills', async (route) => {
    if (route.request().method() === 'GET') {
      await route.fulfill({
        status: 200,
        contentType: 'application/json',
        body: '[]',
      });
      return;
    }
    await route.continue();
  });
  await page.goto('/credit-cards');
  await expect(page.getByRole('heading', { name: 'Credit cards' })).toBeVisible();
  await expect(page.getByText('No credit cards yet')).toBeVisible();
  await expect(page.getByRole('group', { name: 'Credit card summary' })).toHaveCount(0);
  await expect(page.getByRole('button', { name: /^(Bills due|All cards|Fee waivers|Closed) \(/ })).toHaveCount(0);
  await expect(page.getByText('All bills paid')).toHaveCount(0);
  await expect(page.getByRole('button', { name: 'Add card', exact: true })).toHaveCount(2);
});

test('add card defaults primary holder to household owner while editing preserves existing owner', async ({
  page,
}) => {
  await page.goto('/credit-cards');
  const owners = await apiGetJson<{ id: number; name: string; active: boolean }[]>(
    page,
    '/api/v1/owners',
  );
  const activeOwners = owners.filter((item) => item.active);
  const expectedOwner =
    activeOwners.find((item) => item.name.trim().toLowerCase() === E2E_NAME.trim().toLowerCase()) ??
    activeOwners[0];
  expect(expectedOwner, 'expected at least one active owner').toBeTruthy();

  const suffix = uniqueSuffix();
  const cardName = `E2E Owner Default ${suffix}`;

  // Existing card with unassigned owner should remain unassigned when edited.
  await apiJson<CardRow>(page, 'POST', '/api/v1/credit-cards', {
    name: cardName,
    issuer: 'HDFC Bank',
    due_day: 15,
    owner: null,
  });

  await page.reload();
  await page.getByRole('button', { name: 'Add card' }).first().click();
  const addDialog = page.getByRole('dialog', { name: 'Add credit card' });
  await expect(addDialog).toBeVisible();
  await expect(addDialog.getByLabel('Primary holder')).toHaveValue(expectedOwner!.name);
  await addDialog.getByRole('button', { name: 'Cancel' }).click();

  await page.getByRole('button', { name: /^All cards \(/ }).click();
  await page
    .getByRole('region', { name: 'All active credit cards' })
    .getByRole('button', { name: `Edit card ${cardName}` })
    .click();
  const editDialog = page.getByRole('dialog', { name: 'Edit credit card' });
  await expect(editDialog).toBeVisible();
  await expect(editDialog.getByLabel('Primary holder')).toHaveValue('');
});

test('closed cards stay visible in prior billing months and hide from closure month onward', async ({
  page,
}) => {
  await page.goto('/credit-cards');
  const today = await browserToday(page);
  const currentMonth = today.slice(0, 7);
  const previousMonth = shiftMonthKey(currentMonth, -1);
  const suffix = uniqueSuffix();
  const cardName = `E2E Closed Prev ${suffix}`;

  const card = await apiJson<CardRow>(page, 'POST', '/api/v1/credit-cards', {
    name: cardName,
    issuer: 'Axis Bank',
    due_day: 18,
  });
  await apiJson(page, 'PATCH', `/api/v1/credit-cards/${card.id}`, { status: 'closed' });

  await page.reload();
  const billsTable = page.getByRole('region', { name: 'Monthly credit card bills' });
  // Hidden in the closure month (current month).
  await expect(page.getByRole('combobox', { name: 'Billing month' })).toHaveValue(currentMonth.slice(5, 7));
  await expect(page.getByRole('combobox', { name: 'Billing year' })).toHaveValue(currentMonth.slice(0, 4));
  await expect(billsTable.getByText(cardName)).toHaveCount(0);

  // Visible in the month strictly prior to closure even with no bill entered.
  await page.getByRole('button', { name: 'Previous month' }).click();
  await expect(page.getByRole('combobox', { name: 'Billing month' })).toHaveValue(previousMonth.slice(5, 7));
  await expect(page.getByRole('combobox', { name: 'Billing year' })).toHaveValue(previousMonth.slice(0, 4));
  await expect(billsTable.getByText(cardName)).toBeVisible();

  // Still listed under the Closed tab.
  await page.getByRole('button', { name: /^Closed \(/ }).click();
  await expect(
    page.getByRole('region', { name: 'Closed credit cards' }).getByText(cardName),
  ).toBeVisible();
});

test('month and year dropdowns jump directly with Prev/Next and Current month focus restore on desktop and mobile', async ({
  page,
}) => {
  await page.goto('/credit-cards');
  const today = await browserToday(page);
  const currentMonth = today.slice(0, 7);
  const [currentYear, currentMonthPart] = currentMonth.split('-');
  const targetMonth = shiftMonthKey(currentMonth, -14);
  const [targetYear, targetMonthPart] = targetMonth.split('-');
  const prevMonth = shiftMonthKey(targetMonth, -1);

  const monthSelect = page.getByRole('combobox', { name: 'Billing month' });
  const yearSelect = page.getByRole('combobox', { name: 'Billing year' });
  const prevBtn = page.getByRole('button', { name: 'Previous month' });
  const nextBtn = page.getByRole('button', { name: 'Next month' });
  const currentBtn = page.getByRole('button', { name: 'Current month' });

  await expect(monthSelect).toBeVisible();
  await expect(yearSelect).toBeVisible();
  await expect(page.locator('.cc-month-label')).toHaveCount(0);
  await expect(monthSelect).toHaveValue(currentMonthPart);
  await expect(yearSelect).toHaveValue(currentYear);
  await expect(currentBtn).toHaveCount(0);

  const billsHeaders = page.getByRole('region', { name: 'Monthly credit card bills' }).locator('thead th');
  await expect(billsHeaders.last()).toHaveText('Actions');

  await yearSelect.selectOption(targetYear);
  await monthSelect.selectOption(targetMonthPart);
  await expect(monthSelect).toHaveValue(targetMonthPart);
  await expect(yearSelect).toHaveValue(targetYear);
  await expect(currentBtn).toBeVisible();
  await assertNoHorizontalOverflow(page, 'credit cards desktop month picker');

  await prevBtn.click();
  await expect(monthSelect).toHaveValue(prevMonth.slice(5, 7));
  await expect(yearSelect).toHaveValue(prevMonth.slice(0, 4));
  await nextBtn.click();
  await expect(monthSelect).toHaveValue(targetMonthPart);
  await expect(yearSelect).toHaveValue(targetYear);

  await currentBtn.click();
  await expect(monthSelect).toHaveValue(currentMonthPart);
  await expect(yearSelect).toHaveValue(currentYear);
  await expect(monthSelect).toBeFocused();
  await expect(currentBtn).toHaveCount(0);

  await page.setViewportSize({ width: 390, height: 844 });
  await expect(monthSelect).toBeVisible();
  await expect(yearSelect).toBeVisible();
  expect((await monthSelect.boundingBox())?.height ?? 0).toBeGreaterThanOrEqual(40);
  expect((await yearSelect.boundingBox())?.height ?? 0).toBeGreaterThanOrEqual(40);
  expect((await prevBtn.boundingBox())?.height ?? 0).toBeGreaterThanOrEqual(40);
  expect((await nextBtn.boundingBox())?.height ?? 0).toBeGreaterThanOrEqual(40);
  await yearSelect.selectOption(targetYear);
  await monthSelect.selectOption(targetMonthPart);
  await expect(monthSelect).toHaveValue(targetMonthPart);
  await expect(yearSelect).toHaveValue(targetYear);
  await expect(currentBtn).toBeVisible();
  await assertNoHorizontalOverflow(page, 'credit cards mobile month picker');

  await currentBtn.click();
  await expect(monthSelect).toHaveValue(currentMonthPart);
  await expect(yearSelect).toHaveValue(currentYear);
  await expect(monthSelect).toBeFocused();
});

test('all cards supports issuer/limit/renewal/annual-fee sorting, column visibility persistence, middle Edit card placement and global password toggle', async ({
  page,
}) => {
  await page.goto('/credit-cards');
  const suffix = uniqueSuffix();
  const prefix = `CCB ${suffix}`;

  const alpha = await createCard(page, {
    name: `${prefix} Alpha`,
    issuer: 'SBI Card',
    due_day: 12,
    statement_day: 2,
    credit_limit_paise: 5_000_000,
    fee_renewal_month: 11,
    annual_fee_paise: 50_000,
    statement_password: `pw-alpha-${suffix}`,
  });
  const bravo = await createCard(page, {
    name: `${prefix} Bravo`,
    issuer: 'Axis Bank',
    due_day: 18,
    statement_day: 6,
    credit_limit_paise: 20_000_000,
    fee_renewal_month: 3,
    annual_fee_paise: 250_000,
    statement_password: `pw-bravo-${suffix}`,
  });
  const charlie = await createCard(page, {
    name: `${prefix} Charlie`,
    issuer: 'HDFC Bank',
    due_day: 25,
    statement_day: 10,
    credit_limit_paise: 10_000_000,
    fee_renewal_month: 6,
    annual_fee_paise: 0,
  });
  const closedCard = await createCard(page, {
    name: `${prefix} Closed`,
    issuer: 'Kotak Mahindra Bank',
    due_day: 10,
  });
  await apiJson(page, 'PATCH', `/api/v1/credit-cards/${closedCard.id}`, {
    status: 'closed',
  });

  await page.reload();
  await page.getByRole('button', { name: /^All cards \(/ }).click();
  const region = page.getByRole('region', { name: 'All active credit cards' });
  const table = region.locator('table');
  await expect(table).toBeVisible();

  // Streamlined 6-column All cards table: Card, Limit, Stmt / Due day, Annual fee, PDF password, Actions.
  const headers = table.locator('thead th');
  await expect(headers).toHaveCount(6);
  await expect(headers.nth(0)).toContainText('Card');
  await expect(headers.last()).toHaveText('Actions');
  const alphaRow = table.locator('tbody tr').filter({ hasText: alpha.name });
  await expect(alphaRow.locator('td').nth(0)).toContainText('SBI Card');
  await expect(alphaRow.locator('td').nth(3)).toContainText('Renews Nov');
  await expect(alphaRow.locator('td.cell-actions')).toHaveCSS('display', 'table-cell');
  await expect(
    alphaRow.locator('td.cell-actions').getByRole('button', { name: `Edit card ${alpha.name}` }),
  ).toBeVisible();

  const ourOrder = async () =>
    (await table.locator('tbody .cc-card-name-btn').allTextContents())
      .map((text) => text.trim())
      .filter((text) => text.startsWith(prefix));
  const headerButton = (label: string) =>
    table.locator('thead').getByRole('button', { name: label, exact: true });
  const headerCell = (label: string) =>
    table.locator('thead th').filter({ hasText: label });
  const desktopSort = page.locator('#cc-card-sort-desktop');

  // Sort by Issuer and Renewal via desktop sort control, Limit and Annual fee via headers.
  await desktopSort.selectOption('issuer:asc');
  expect(await ourOrder()).toEqual([bravo.name, charlie.name, alpha.name]);

  await headerButton('Limit').click();
  await expect(headerCell('Limit')).toHaveAttribute('aria-sort', 'ascending');
  expect(await ourOrder()).toEqual([alpha.name, charlie.name, bravo.name]);
  await headerButton('Limit').click();
  await expect(headerCell('Limit')).toHaveAttribute('aria-sort', 'descending');
  expect(await ourOrder()).toEqual([bravo.name, charlie.name, alpha.name]);

  await desktopSort.selectOption('renewal:asc');
  expect(await ourOrder()).toEqual([bravo.name, charlie.name, alpha.name]);

  await headerButton('Annual fee').click();
  await expect(headerCell('Annual fee')).toHaveAttribute('aria-sort', 'ascending');
  expect(await ourOrder()).toEqual([charlie.name, alpha.name, bravo.name]);
  await headerButton('Annual fee').click();
  await expect(headerCell('Annual fee')).toHaveAttribute('aria-sort', 'descending');
  expect(await ourOrder()).toEqual([bravo.name, alpha.name, charlie.name]);

  // Column visibility toggle hides optional columns (including PDF password) and persists across reload.
  const columnsBtn = page.getByRole('button', { name: /^Columns \(/ });
  await columnsBtn.click();
  const popover = page.getByRole('group', { name: 'Toggle table columns' });
  await expect(popover).toBeVisible();
  await popover.getByLabel('Annual fee').uncheck();
  await popover.getByLabel('PDF password').uncheck();
  await page.keyboard.press('Escape');
  await expect(popover).toHaveCount(0);
  await expect(columnsBtn).toBeFocused();
  await expect(headerCell('Annual fee')).toHaveCount(0);
  await expect(headerCell('PDF password')).toHaveCount(0);
  await expect(headerCell('Card')).toHaveCount(1);
  await expect(headerCell('Actions')).toHaveCount(1);

  await page.reload();
  await page.getByRole('button', { name: /^All cards \(/ }).click();
  await expect(headerCell('Annual fee')).toHaveCount(0);
  await expect(headerCell('PDF password')).toHaveCount(0);

  // Restore all columns via Show all.
  await columnsBtn.click();
  await popover.getByRole('button', { name: 'Show all' }).click();
  await expect(headerCell('Annual fee')).toHaveCount(1);
  await expect(headerCell('PDF password')).toHaveCount(1);
  await page.keyboard.press('Escape');

  // Global Show passwords / Hide passwords toggle reveals and clears all passwords safely.
  const showPwBtn = page
    .locator('.cc-cards-toolbar.desktop-only')
    .getByRole('button', { name: 'Show passwords' });
  await expect(showPwBtn).toHaveAttribute('aria-pressed', 'false');
  await showPwBtn.click();
  const hidePwBtn = page
    .locator('.cc-cards-toolbar.desktop-only')
    .getByRole('button', { name: 'Hide passwords' });
  await expect(hidePwBtn).toHaveAttribute('aria-pressed', 'true');
  await expect(table).toContainText(`pw-alpha-${suffix}`);
  await expect(table).toContainText(`pw-bravo-${suffix}`);

  // Passwords are never persisted to localStorage.
  const storedValues = await page.evaluate(() => JSON.stringify(window.localStorage));
  expect(storedValues).not.toContain(`pw-alpha-${suffix}`);
  expect(storedValues).not.toContain(`pw-bravo-${suffix}`);

  await hidePwBtn.click();
  await expect(table).not.toContainText(`pw-alpha-${suffix}`);
  await expect(table).not.toContainText(`pw-bravo-${suffix}`);

  await assertNoHorizontalOverflow(page, 'all cards batch b desktop');

  // Closed table keeps Edit card inline inside Actions alongside the menu.
  await page.getByRole('button', { name: /^Closed \(/ }).click();
  const closedRegion = page.getByRole('region', { name: 'Closed credit cards' });
  const closedTable = closedRegion.locator('table');
  await expect(closedTable.locator('thead th')).toHaveCount(4);
  const closedRow = closedTable.locator('tbody tr').filter({ hasText: closedCard.name });
  await expect(
    closedRow.locator('td.cell-actions').getByRole('button', { name: `Edit card ${closedCard.name}` }),
  ).toBeVisible();
  await expect(closedRow.locator('td.cell-actions')).toHaveCSS('display', 'table-cell');

  // Mobile: sort select supports new options, global password toggle works, no overflow.
  await page.setViewportSize({ width: 390, height: 844 });
  await page.getByRole('button', { name: /^Cards \(/ }).click();
  const mobileSort = page.locator('#cc-card-sort');
  await mobileSort.selectOption('annualFee:desc');
  const mobileOrder = async () =>
    (await page.locator('ul.mobile-card-list .cc-card-name-btn').allTextContents())
      .map((text) => text.trim())
      .filter((text) => text.startsWith(prefix));
  expect(await mobileOrder()).toEqual([bravo.name, alpha.name, charlie.name]);

  const mobileShowPw = page
    .locator('.cc-mobile-sort')
    .getByRole('button', { name: 'Show passwords' });
  await mobileShowPw.click();
  const mobileList = page.locator('ul.mobile-card-list');
  await expect(mobileList).toContainText(`pw-alpha-${suffix}`);
  await expect(mobileList).toContainText(`pw-bravo-${suffix}`);
  await page.locator('.cc-mobile-sort').getByRole('button', { name: 'Hide passwords' }).click();
  await expect(mobileList).not.toContainText(`pw-alpha-${suffix}`);
  await assertNoHorizontalOverflow(page, 'all cards batch b mobile');
});

for (const viewport of [
  { name: 'desktop', width: 1440, height: 1000 },
  { name: 'mobile', width: 390, height: 844 },
]) {
  test(`default credit card pre-selects in add expense and clears when closed on ${viewport.name}`, async ({
    page,
  }) => {
    await page.setViewportSize({ width: viewport.width, height: viewport.height });
    const suffix = uniqueSuffix();
    const cardA = await createCard(page, {
      name: `Default Card ${suffix}`,
      issuer: 'HDFC Bank',
      due_day: 20,
      owner: E2E_NAME,
    });
    const cardB = await createCard(page, {
      name: `Backup Card ${suffix}`,
      issuer: 'ICICI Bank',
      due_day: 22,
      owner: E2E_NAME,
    });

    await page.goto('/credit-cards');
    const allCardsTabLabel = viewport.width <= 768 ? /^Cards \(/ : /^All cards \(/;
    await page.getByRole('button', { name: allCardsTabLabel }).click();

    const defaultSelect = page.locator('#cc-default-card');
    await expect(defaultSelect).toBeVisible();
    await defaultSelect.selectOption(String(cardA.id));
    await expect(defaultSelect).toHaveValue(String(cardA.id));
    await expect(page.getByText(`${cardA.name} set as default credit card.`)).toBeVisible();
    await assertNoHorizontalOverflow(page, `default card select ${viewport.name}`);

    // Navigate to Expenses and confirm switching payment method to Credit card pre-selects cardA.
    await page.goto('/expenses');
    const isMobile = viewport.width <= 768;
    const addButton = isMobile ? page.locator('.exp-fab') : page.locator('.exp-head-add');
    await addButton.click();
    const dialog = page.getByRole('dialog', { name: 'Add expense' });
    await expect(dialog).toBeVisible();
    await dialog.locator('#exp-payment').selectOption('credit_card');
    await expect(dialog.locator('#exp-card')).toHaveValue(String(cardA.id));
    await dialog.getByRole('button', { name: 'Cancel' }).click();
    await expect(dialog).toBeHidden();

    // Close the default card via API and verify Add expense gracefully falls back to empty.
    await apiJson(page, 'PATCH', `/api/v1/credit-cards/${cardA.id}`, { status: 'closed' });
    await page.goto('/expenses');
    await addButton.click();
    const dialogAfterClose = page.getByRole('dialog', { name: 'Add expense' });
    await expect(dialogAfterClose).toBeVisible();
    await dialogAfterClose.locator('#exp-payment').selectOption('credit_card');
    await expect(dialogAfterClose.locator('#exp-card')).toHaveValue('');
    // Backup active card remains selectable.
    await expect(dialogAfterClose.locator(`#exp-card option[value="${cardB.id}"]`)).toHaveCount(1);
    await dialogAfterClose.getByRole('button', { name: 'Cancel' }).click();
    await assertNoHorizontalOverflow(page, `default card closed fallback ${viewport.name}`);
  });

  test(`set and clear default credit card from Expenses Add sheet (${viewport.name})`, async ({
    page,
  }) => {
    await page.setViewportSize({ width: viewport.width, height: viewport.height });
    const suffix = uniqueSuffix();
    const cardA = await createCard(page, {
      name: `Exp Default A ${suffix}`,
      issuer: 'HDFC Bank',
      due_day: 20,
      owner: E2E_NAME,
    });
    const cardB = await createCard(page, {
      name: `Exp Default B ${suffix}`,
      issuer: 'Axis Bank',
      due_day: 25,
      owner: E2E_NAME,
    });

    await page.goto('/expenses');
    await page.evaluate(() => window.localStorage.removeItem('wt_cc_default_card_id_v1'));

    const isMobile = viewport.width <= 768;
    const addButton = isMobile ? page.locator('.exp-fab') : page.locator('.exp-head-add');
    await addButton.click();

    const dialog = page.getByRole('dialog', { name: 'Add expense' });
    await expect(dialog).toBeVisible();
    await dialog.locator('#exp-payment').selectOption('credit_card');
    await expect(dialog.locator('#exp-card')).toHaveValue('');
    await expect(
      dialog.getByText(/Pick a card and click Set as default/),
    ).toBeVisible();

    // Select cardA and set it as default directly from Expenses.
    await dialog.locator('#exp-card').selectOption(String(cardA.id));
    await dialog.getByRole('button', { name: 'Set as default card' }).click();
    await expect(
      dialog.getByText('Saved as default for new credit card expenses.'),
    ).toBeVisible();
    await expect(dialog.getByText('Default card for new expenses')).toBeVisible();
    await expect(dialog.getByRole('button', { name: 'Clear default' })).toBeVisible();
    await assertNoHorizontalOverflow(page, `expenses set default card ${viewport.name}`);

    // Close and reopen Add expense: cardA should be pre-selected as default.
    await dialog.getByRole('button', { name: 'Cancel' }).click();
    await expect(dialog).toBeHidden();
    await addButton.click();
    const reopenDialog = page.getByRole('dialog', { name: 'Add expense' });
    await expect(reopenDialog).toBeVisible();
    await reopenDialog.locator('#exp-payment').selectOption('credit_card');
    await expect(reopenDialog.locator('#exp-card')).toHaveValue(String(cardA.id));
    await expect(reopenDialog.getByText('Default card for new expenses')).toBeVisible();

    // Selecting a different active card offers Set as default card.
    await reopenDialog.locator('#exp-card').selectOption(String(cardB.id));
    await expect(reopenDialog.getByRole('button', { name: 'Set as default card' })).toBeVisible();

    // Switch back to cardA and clear the default.
    await reopenDialog.locator('#exp-card').selectOption(String(cardA.id));
    await reopenDialog.getByRole('button', { name: 'Clear default' }).click();
    await expect(reopenDialog.getByText('Default credit card cleared.')).toBeVisible();
    await expect(reopenDialog.getByRole('button', { name: 'Set as default card' })).toBeVisible();
    await reopenDialog.getByRole('button', { name: 'Cancel' }).click();
    await expect(reopenDialog).toBeHidden();

    // Reopening Add expense no longer pre-selects a card.
    await addButton.click();
    const afterClearDialog = page.getByRole('dialog', { name: 'Add expense' });
    await expect(afterClearDialog).toBeVisible();
    await afterClearDialog.locator('#exp-payment').selectOption('credit_card');
    await expect(afterClearDialog.locator('#exp-card')).toHaveValue('');
    await expect(
      afterClearDialog.getByText(/Pick a card and click Set as default/),
    ).toBeVisible();
    await afterClearDialog.getByRole('button', { name: 'Cancel' }).click();
  });
}

test('remembers custom Paid via app names in Credit cards dropdown', async ({ page }) => {
  await page.setViewportSize({ width: 1280, height: 800 });
  const suffix = uniqueSuffix();
  const cardAName = `PaidVia A ${suffix}`;
  const cardBName = `PaidVia B ${suffix}`;
  const customApp = `CheQ Custom ${suffix}`;

  await createCard(page, {
    name: cardAName,
    issuer: 'HDFC Bank',
    due_day: 20,
    owner: E2E_NAME,
  });
  await createCard(page, {
    name: cardBName,
    issuer: 'Axis Bank',
    due_day: 25,
    owner: E2E_NAME,
  });

  await page.goto('/credit-cards');
  const billsRegion = page.getByRole('region', { name: 'Monthly credit card bills' });
  await expect(billsRegion).toBeVisible();

  // Enter bill for Card A with a custom Paid via app via Other.
  await billsRegion.locator('tbody tr').filter({ hasText: cardAName })
    .getByRole('button', { name: 'Enter bill' }).click();

  const billDialogA = page.getByRole('dialog', { name: `Enter bill: ${cardAName}` });
  await expect(billDialogA).toBeVisible();
  await billDialogA.locator('#bill-statement-amount').fill('1500');
  await billDialogA.locator('#bill-paid-via').selectOption('__other__');
  await billDialogA.locator('#bill-paid-via-custom').fill(customApp);
  await billDialogA.getByRole('button', { name: 'Save bill' }).click();
  await expect(billDialogA).toBeHidden();

  // Open Enter bill for Card B: the saved custom app is immediately listed in the dropdown.
  await billsRegion.locator('tbody tr').filter({ hasText: cardBName })
    .getByRole('button', { name: 'Enter bill' }).click();

  const billDialogB = page.getByRole('dialog', { name: `Enter bill: ${cardBName}` });
  await expect(billDialogB).toBeVisible();
  await expect(billDialogB.locator(`#bill-paid-via option[value="${customApp}"]`)).toHaveCount(1);
  await billDialogB.locator('#bill-paid-via').selectOption(customApp);
  await expect(billDialogB.locator('#bill-paid-via')).toHaveValue(customApp);
  await expect(billDialogB.locator('#bill-paid-via-custom')).toHaveCount(0);
  await billDialogB.getByRole('button', { name: 'Cancel' }).click();
  await expect(billDialogB).toBeHidden();

  // Mark paid modal for Card A selects the saved custom app directly.
  await billsRegion.locator('tbody tr').filter({ hasText: cardAName })
    .getByRole('button', { name: 'Mark paid' }).click();
  const payDialogA = page.getByRole('dialog', { name: `Mark paid: ${cardAName}` });
  await expect(payDialogA).toBeVisible();
  await expect(payDialogA.locator('#pay-via-app')).toHaveValue(customApp);
  await expect(payDialogA.locator('#pay-via-app-custom')).toHaveCount(0);
  await payDialogA.getByRole('button', { name: 'Cancel' }).click();
  await expect(payDialogA).toBeHidden();

  // Editing Card A's bill selects the custom app directly instead of Other.
  await billsRegion.locator('tbody tr').filter({ hasText: cardAName })
    .getByRole('button', { name: `Actions for ${cardAName}` }).click();
  await page.getByRole('menuitem', { name: 'Edit bill' }).click();

  const editDialogA = page.getByRole('dialog', { name: `Edit bill: ${cardAName}` });
  await expect(editDialogA).toBeVisible();
  await expect(editDialogA.locator('#bill-paid-via')).toHaveValue(customApp);
  await expect(editDialogA.locator('#bill-paid-via-custom')).toHaveCount(0);
  await editDialogA.getByRole('button', { name: 'Cancel' }).click();
});
