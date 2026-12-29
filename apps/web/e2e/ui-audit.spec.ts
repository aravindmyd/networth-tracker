import { mkdirSync } from 'node:fs';
import { join } from 'node:path';
import { apiPost, E2E_NAME, expect, freshContext, test, uniqueSuffix } from './support';

const OUT_DIR = join(process.cwd(), 'test-results', 'ui-audit');

const VIEWPORTS = [
  { name: 'desktop', width: 1440, height: 900 },
  { name: 'mobile', width: 390, height: 844 },
] as const;

test('capture UI audit screenshots across key routes at 1440px and 390px', async ({
  page,
  browser,
}) => {
  mkdirSync(OUT_DIR, { recursive: true });
  const suffix = uniqueSuffix();

  // Seed one representative asset and loan so detail views have content.
  const assetRes = await apiPost(page, '/api/v1/assets', {
    category: 'epf',
    name: `Audit EPF ${suffix}`,
    invested_paise: 14_141_020,
    current_value_paise: 15_185_600,
    owner_allocations: { [E2E_NAME]: 100 },
  });
  expect(assetRes.ok(), await assetRes.text()).toBeTruthy();
  const asset = (await assetRes.json()) as { id: number };

  const loanRes = await apiPost(page, '/api/v1/loans', {
    type: 'personal',
    name: `Audit Home Loan ${suffix}`,
    principal_paise: 50_000_000,
    annual_rate_pct: '8.5',
    tenure_months: 120,
    owner: E2E_NAME,
  });
  expect(loanRes.ok(), await loanRes.text()).toBeTruthy();
  const loan = (await loanRes.json()) as { id: number };

  const routes = [
    { slug: 'dashboard', path: '/' },
    { slug: 'assets', path: '/assets' },
    { slug: 'asset-detail-overview', path: `/assets/${asset.id}` },
    { slug: 'asset-detail-documents', path: `/assets/${asset.id}#media` },
    { slug: 'loans', path: '/loans' },
    { slug: 'loan-detail-overview', path: `/loans/${loan.id}` },
    { slug: 'insurance', path: '/insurance' },
    { slug: 'businesses', path: '/businesses' },
    { slug: 'goals', path: '/goals' },
    { slug: 'history', path: '/history' },
    { slug: 'activity', path: '/history?tab=activity' },
    { slug: 'notifications', path: '/notifications' },
    { slug: 'settings', path: '/settings' },
  ];

  for (const vp of VIEWPORTS) {
    await page.setViewportSize({ width: vp.width, height: vp.height });
    for (const route of routes) {
      await page.goto(route.path);
      await expect(page.getByRole('heading').first()).toBeVisible();
      await page.waitForTimeout(200);
      await page.screenshot({
        path: join(OUT_DIR, `${route.slug}-${vp.name}.png`),
        fullPage: true,
      });
    }
  }

  // Capture unauthenticated auth pages in a clean browser context.
  const anonContext = await freshContext(browser);
  const anonPage = await anonContext.newPage();
  for (const vp of VIEWPORTS) {
    await anonPage.setViewportSize({ width: vp.width, height: vp.height });
    for (const route of [
      { slug: 'login', path: '/login' },
      { slug: 'register', path: '/register' },
      { slug: 'forgot-password', path: '/forgot-password' },
    ]) {
      await anonPage.goto(route.path);
      await expect(anonPage.getByRole('heading').first()).toBeVisible();
      await anonPage.waitForTimeout(150);
      await anonPage.screenshot({
        path: join(OUT_DIR, `${route.slug}-${vp.name}.png`),
        fullPage: true,
      });
    }
  }
  await anonContext.close();
});
