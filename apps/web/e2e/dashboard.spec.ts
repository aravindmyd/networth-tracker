import { expect, test } from './support';

test('dashboard shows net worth hero, needs-attention list, four stats and aligned cards', async ({
  page,
}) => {
  await page.goto('/');
  await expect(page.getByRole('heading', { name: 'Dashboard' })).toBeVisible();
  await expect(page.locator('.hero-card')).toBeVisible();
  await expect(page.locator('.hero-card .hero-figure')).toContainText('₹');
  await expect(page.getByRole('heading', { name: 'Needs attention' })).toBeVisible();
  await expect(page.locator('.attention-card .card-link')).toHaveAttribute(
    'href',
    '/notifications',
  );
  await expect(page.locator('.attention-card .card-link')).toHaveText('View all');

  const stats = page.locator('.dash-grid > .stat-card');
  await expect(stats).toHaveCount(4);
  await expect(stats.locator('.stat-card-label')).toHaveText([
    'Total assets',
    'Total liabilities',
    'Total invested',
    'Annualised return (XIRR)',
  ]);
  await expect(page.locator('.hero-card .stat-card')).toHaveCount(0);

  await expect(page.locator('.allocation-card')).toBeVisible();
  await expect(page.locator('.loan-summary-card')).toBeVisible();
  await expect(page.locator('.dash-grid .coming-up-card')).toHaveCount(0);
  await expect(page.getByRole('heading', { name: 'Coming up' })).toHaveCount(0);
  await expect(page.getByRole('heading', { name: 'Recent activity' })).toHaveCount(0);
  await expect(page.getByRole('heading', { name: 'Net worth trend' })).toHaveCount(0);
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
      hero: rect('.hero-card'),
      attention: rect('.attention-card'),
      allocation: rect('.allocation-card'),
      loan: rect('.loan-summary-card'),
    };
  });
  expect(boxes.hero && boxes.attention && boxes.allocation && boxes.loan).toBeTruthy();
  expect(boxes.hero!.y).toBeCloseTo(boxes.attention!.y, 0);
  expect(boxes.hero!.height).toBeCloseTo(boxes.attention!.height, 0);
  expect(boxes.allocation!.y).toBeCloseTo(boxes.loan!.y, 0);
  expect(boxes.allocation!.height).toBeCloseTo(boxes.loan!.height, 0);
  // Both two-card rows use the same shared 12-column tracks, so their gutters align.
  expect(boxes.allocation!.x).toBeCloseTo(boxes.hero!.x, 0);
  expect(boxes.loan!.x).toBeCloseTo(boxes.attention!.x, 0);
});
