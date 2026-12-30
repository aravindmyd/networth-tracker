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
