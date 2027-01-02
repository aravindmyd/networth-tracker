import type { Locator } from '@playwright/test';
import { assertNoHorizontalOverflow, expect, test } from './support';

const upcomingFixture = [
  {
    kind: 'insurance_premium',
    source_type: 'insurance_policy',
    source_id: 31,
    policy_id: 301,
    loan_id: null,
    title: 'Overdue health premium',
    due_date: '2026-12-20',
    days_until: -7,
    overdue: true,
    amount_paise: 2_400_000,
  },
  {
    kind: 'emi',
    source_type: 'loan',
    source_id: 41,
    loan_id: 401,
    policy_id: null,
    title: 'Overdue car EMI',
    due_date: '2026-12-24',
    days_until: -3,
    overdue: true,
    amount_paise: 1_680_000,
  },
  {
    kind: 'insurance_premium',
    source_type: 'insurance_policy',
    source_id: 32,
    policy_id: 302,
    loan_id: null,
    title: 'Term plan premium',
    due_date: '2026-12-29',
    days_until: 2,
    overdue: false,
    amount_paise: 1_800_000,
  },
  {
    kind: 'emi',
    source_type: 'loan',
    source_id: 42,
    loan_id: 402,
    policy_id: null,
    title: 'Home loan EMI',
    due_date: '2027-01-06',
    days_until: 10,
    overdue: false,
    amount_paise: 3_800_000,
  },
  {
    kind: 'loan_maturity',
    source_type: 'loan',
    source_id: 43,
    loan_id: 403,
    policy_id: null,
    title: 'Bike loan closing',
    due_date: '2027-01-20',
    days_until: 24,
    overdue: false,
    amount_paise: 5_500_000,
  },
  {
    kind: 'emi',
    source_type: 'loan',
    source_id: 41,
    loan_id: 401,
    policy_id: null,
    title: 'Overdue car EMI duplicate',
    due_date: '2026-12-24',
    days_until: -3,
    overdue: true,
    amount_paise: 1_680_000,
  },
  {
    kind: 'emi',
    source_type: 'loan',
    source_id: 44,
    loan_id: 404,
    policy_id: null,
    title: 'Beyond window EMI',
    due_date: '2027-02-10',
    days_until: 45,
    overdue: false,
    amount_paise: 1_000_000,
  },
];

async function expectVisibleFocus(locator: Locator) {
  await expect(locator).toBeFocused();
  const outline = await locator.evaluate((element: HTMLElement) => {
    const style = getComputedStyle(element);
    return {
      style: style.outlineStyle,
      width: Number.parseFloat(style.outlineWidth),
    };
  });
  expect(outline.style).not.toBe('none');
  expect(outline.width).toBeGreaterThan(0);
}

test('dashboard shows five stat cards, red liabilities/outstanding, allocation, loan summary, and needs attention', async ({
  page,
}) => {
  await page.route('**/api/v1/upcoming*', async (route) => {
    await route.fulfill({
      status: 200,
      contentType: 'application/json',
      body: JSON.stringify(upcomingFixture),
    });
  });

  await page.goto('/');
  await expect(page.getByRole('heading', { name: 'Dashboard' })).toBeVisible();
  const stats = page.locator('.dash-stats > .stat-card');
  await expect(stats).toHaveCount(5);
  await expect(stats.locator('.stat-card-label')).toHaveText([
    'Net worth',
    'Total assets',
    'Total liabilities',
    'Total invested',
    'Annualised return (XIRR)',
  ]);
  await expect(stats.nth(0).locator('.stat-card-value')).toContainText('₹');
  await expect(stats.nth(2)).toHaveClass(/stat-card-red/);
  await expect(page.locator('.loan-summary-row').first().locator('.summary-icon')).toHaveClass(
    /summary-icon-red/,
  );

  await expect(page.getByRole('heading', { name: 'Needs attention' })).toBeVisible();
  const viewAll = page.locator('.attention-card .card-link');
  await expect(viewAll).toHaveAttribute('href', '/notifications');
  await expect(viewAll).toHaveText('View all');

  const rows = page.locator('.attention-card .upcoming-item');
  await expect(rows).toHaveCount(5);
  await expect(rows.locator('.upcoming-title')).toHaveText([
    'Overdue health premium',
    'Overdue car EMI',
    'Term plan premium',
    'Home loan EMI',
    'Bike loan closing',
  ]);
  const rowHrefs = await rows
    .locator('.upcoming-row')
    .evaluateAll((elements) => elements.map((element) => element.getAttribute('href')));
  expect(rowHrefs).toEqual([
    '/insurance',
    '/loans/401',
    '/insurance',
    '/loans/402',
    '/loans/403',
  ]);
  await expect(page.getByText('Overdue car EMI duplicate')).toHaveCount(0);
  await expect(page.getByText('Beyond window EMI')).toHaveCount(0);

  await viewAll.focus();
  await expectVisibleFocus(viewAll);
  await page.keyboard.press('Tab');
  await expectVisibleFocus(rows.locator('.upcoming-row').first());

  await expect(page.locator('.allocation-card')).toBeVisible();
  await expect(page.locator('.loan-summary-card')).toBeVisible();
  await expect(page.locator('.dash-grid .coming-up-card')).toHaveCount(0);
  await expect(page.getByRole('heading', { name: 'Coming up' })).toHaveCount(0);
  await expect(page.getByRole('heading', { name: 'Recent activity' })).toHaveCount(0);
  await expect(page.getByRole('link', { name: 'View activity' })).toHaveAttribute(
    'href',
    '/history?tab=activity',
  );

  const boxes = await page.evaluate(() => {
    const rect = (selector: string) => {
      const element = document.querySelector<HTMLElement>(selector);
      if (!element) return null;
      const box = element.getBoundingClientRect();
      return { x: box.left, y: box.top, width: box.width, height: box.height };
    };
    return {
      allocation: rect('.allocation-card'),
      loan: rect('.loan-summary-card'),
      attention: rect('.attention-card'),
    };
  });
  expect(boxes.allocation && boxes.loan && boxes.attention).toBeTruthy();
  expect(boxes.allocation!.y).toBeCloseTo(boxes.loan!.y, 0);
  expect(boxes.allocation!.height).toBeCloseTo(boxes.loan!.height, 0);
});

test('dashboard has zero horizontal overflow on desktop and mobile in light and dark mode', async ({
  page,
}) => {
  await page.setViewportSize({ width: 1440, height: 900 });
  await page.goto('/');
  await expect(page.getByRole('heading', { name: 'Dashboard' })).toBeVisible();
  await assertNoHorizontalOverflow(page, 'desktop dashboard light');

  await page.evaluate(() => {
    document.documentElement.dataset.theme = 'dark';
  });
  await assertNoHorizontalOverflow(page, 'desktop dashboard dark');

  await page.setViewportSize({ width: 390, height: 844 });
  await assertNoHorizontalOverflow(page, 'mobile dashboard dark');

  await page.evaluate(() => {
    document.documentElement.dataset.theme = 'light';
  });
  await assertNoHorizontalOverflow(page, 'mobile dashboard light');
});

test('combined custom view shows MoM % when prior scoped snapshot exists and fallback note otherwise', async ({
  page,
}) => {
  const customView = {
    id: 901,
    name: 'Partners View',
    members: ['Aarav', 'Priya'],
    created_at: '2026-10-01T00:00:00Z',
  };
  const scopedNetWorth = {
    household_id: 1,
    assets_paise: 11_000_000,
    liabilities_paise: 4_000_000,
    net_worth_paise: 7_000_000,
    invested_paise: 9_000_000,
    monthly_emi_paise: 0,
    monthly_income_paise: 0,
    emi_ratio_pct: null,
    asset_lines: [],
    card_bills_unpaid_paise: 0,
    portfolio_xirr_pct: null,
    xirr_asset_count: 0,
    asset_count: 1,
  };
  let scopedHistory: Array<{
    id: number;
    month: string;
    source: string;
    assets_paise: number;
    liabilities_paise: number;
    net_worth_paise: number;
    invested_paise: number;
    note: string | null;
    locked: boolean;
  }> = [
    {
      id: 700,
      month: '2026-11',
      source: 'manual',
      assets_paise: 10_000_000,
      liabilities_paise: 5_000_000,
      net_worth_paise: 5_000_000,
      invested_paise: 9_000_000,
      note: null,
      locked: false,
    },
  ];

  await page.route('**/api/v1/views', async (route) => {
    if (route.request().method() === 'GET') {
      await route.fulfill({
        status: 200,
        contentType: 'application/json',
        body: JSON.stringify([customView]),
      });
      return;
    }
    await route.continue();
  });
  await page.route('**/api/v1/networth?view_id=901', async (route) => {
    await route.fulfill({
      status: 200,
      contentType: 'application/json',
      body: JSON.stringify(scopedNetWorth),
    });
  });
  await page.route('**/api/v1/history?view_id=901', async (route) => {
    await route.fulfill({
      status: 200,
      contentType: 'application/json',
      body: JSON.stringify(scopedHistory),
    });
  });
  await page.route('**/api/v1/assets?*view_id=901*', async (route) => {
    await route.fulfill({
      status: 200,
      contentType: 'application/json',
      body: JSON.stringify([]),
    });
  });
  await page.route('**/api/v1/loans?*view_id=901*', async (route) => {
    await route.fulfill({
      status: 200,
      contentType: 'application/json',
      body: JSON.stringify([]),
    });
  });

  await page.goto('/');
  await page.getByLabel('Household view').selectOption({ label: 'Partners View' });
  await expect(page.getByLabel('Household view')).toHaveValue('view:901');

  const stats = page.locator('.dash-stats > .stat-card');
  // Net worth: 7,000,000 vs 5,000,000 = +₹20,000 (40.0%)
  await expect(stats.nth(0)).toContainText('↑ ₹20,000 (40.0%) vs Nov');
  await expect(stats.nth(0).locator('.stat-card-hint')).toHaveClass(/is-positive/);
  // Assets: 11,000,000 vs 10,000,000 = +₹10,000 (10.0%)
  await expect(stats.nth(1)).toContainText('↑ ₹10,000 (10.0%) vs Nov');
  await expect(stats.nth(1).locator('.stat-card-hint')).toHaveClass(/is-positive/);
  // Liabilities: 4,000,000 vs 5,000,000 = -₹10,000 (20.0%) (green because lower debt is better)
  await expect(stats.nth(2)).toContainText('↓ ₹10,000 (20.0%) vs Nov');
  await expect(stats.nth(2).locator('.stat-card-hint')).toHaveClass(/is-positive/);
  // Invested: 9,000,000 vs 9,000,000 = No change vs Nov
  await expect(stats.nth(3)).toContainText('No change vs Nov');
  await expect(stats.nth(3).locator('.stat-card-hint')).toHaveClass(/is-muted/);
  await expect(page.locator('.dash-compare-note')).toContainText(
    'Compared with the November 2026 month-end snapshot for Partners View.',
  );

  // When no prior scoped snapshot exists, show the clean fallback note.
  scopedHistory = [];
  await page.reload();
  await expect(page.getByLabel('Household view')).toHaveValue('view:901');
  await expect(page.locator('.dash-compare-note')).toContainText(
    'No previous month snapshot for Partners View yet.',
  );
  await expect(stats.nth(0)).not.toContainText('% vs');
});

test('dashboard empty-baseline note can record a snapshot on a combined custom view', async ({
  page,
}) => {
  const consoleErrors: string[] = [];
  page.on('console', (msg) => {
    if (msg.type() === 'error') consoleErrors.push(msg.text());
  });

  const customView = {
    id: 902,
    name: 'Quick Snap View',
    members: ['Aarav', 'Priya'],
    created_at: '2026-10-01T00:00:00Z',
  };
  const scopedNetWorth = {
    household_id: 1,
    assets_paise: 11_000_000,
    liabilities_paise: 4_000_000,
    net_worth_paise: 7_000_000,
    invested_paise: 9_000_000,
    monthly_emi_paise: 0,
    monthly_income_paise: 0,
    emi_ratio_pct: null,
    asset_lines: [],
    card_bills_unpaid_paise: 0,
    portfolio_xirr_pct: null,
    xirr_asset_count: 0,
    asset_count: 1,
  };

  let historyFetchCount = 0;
  let capturedSnapshotMonth = '';
  let releaseSnapshot: (() => void) | null = null;
  const snapshotGate = new Promise<void>((resolve) => {
    releaseSnapshot = resolve;
  });

  await page.route('**/api/v1/views', async (route) => {
    if (route.request().method() === 'GET') {
      await route.fulfill({
        status: 200,
        contentType: 'application/json',
        body: JSON.stringify([customView]),
      });
      return;
    }
    await route.continue();
  });
  await page.route('**/api/v1/networth?view_id=902', async (route) => {
    await route.fulfill({
      status: 200,
      contentType: 'application/json',
      body: JSON.stringify(scopedNetWorth),
    });
  });
  await page.route('**/api/v1/history?view_id=902', async (route) => {
    historyFetchCount += 1;
    await route.fulfill({
      status: 200,
      contentType: 'application/json',
      body: JSON.stringify([]),
    });
  });
  await page.route('**/api/v1/assets?*view_id=902*', async (route) => {
    await route.fulfill({
      status: 200,
      contentType: 'application/json',
      body: JSON.stringify([]),
    });
  });
  await page.route('**/api/v1/loans?*view_id=902*', async (route) => {
    await route.fulfill({
      status: 200,
      contentType: 'application/json',
      body: JSON.stringify([]),
    });
  });
  await page.route('**/api/v1/history/snapshots', async (route) => {
    if (route.request().method() === 'POST') {
      const payload = JSON.parse(route.request().postData() ?? '{}') as { month?: string };
      capturedSnapshotMonth = payload.month ?? '';
      await snapshotGate;
      await route.fulfill({
        status: 201,
        contentType: 'application/json',
        body: JSON.stringify({
          id: 999,
          month: capturedSnapshotMonth || '2027-01',
          source: 'manual',
          assets_paise: 11_000_000,
          liabilities_paise: 4_000_000,
          net_worth_paise: 7_000_000,
          invested_paise: 9_000_000,
          note: null,
          locked: false,
        }),
      });
      return;
    }
    await route.continue();
  });

  await page.goto('/');
  await page.getByLabel('Household view').selectOption({ label: 'Quick Snap View' });
  await expect(page.getByLabel('Household view')).toHaveValue('view:902');
  await expect(page.locator('.dash-compare-note')).toContainText(
    'No previous month snapshot for Quick Snap View yet.',
  );

  const initialHistoryFetches = historyFetchCount;
  const recordBtn = page.locator('.dash-compare-note').getByRole('button', {
    name: 'Record snapshot',
  });
  await expect(recordBtn).toBeVisible();
  await expect(
    page.locator('.dash-compare-note').getByRole('link', { name: 'History' }),
  ).toHaveAttribute('href', '/history');

  await recordBtn.click();
  await expect(
    page.locator('.dash-compare-note').getByRole('button', { name: 'Recording…' }),
  ).toBeDisabled();

  releaseSnapshot!();

  await expect(page.locator('.dash-compare-status.is-success')).toContainText(
    'Snapshot recorded for',
  );
  expect(capturedSnapshotMonth).toMatch(/^\d{4}-(0[1-9]|1[0-2])$/);
  await expect.poll(() => historyFetchCount).toBeGreaterThan(initialHistoryFetches);
  await assertNoHorizontalOverflow(page, 'desktop quick snapshot note');

  await page.setViewportSize({ width: 390, height: 844 });
  await assertNoHorizontalOverflow(page, 'mobile quick snapshot note');
  const mobileBox = await recordBtn.boundingBox();
  expect(mobileBox?.height ?? 0).toBeGreaterThanOrEqual(40);
  expect(consoleErrors).toEqual([]);
});
