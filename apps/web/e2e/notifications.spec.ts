import { expect, test } from '@playwright/test';

const initialNotifications = [
  {
    id: 1,
    occurred_at: '2026-12-28T02:30:00Z',
    kind: 'emi',
    item_key: 'emi:loan:12:2027-01-05',
    title: 'Home loan EMI',
    summary: 'Home loan EMI due in 8 days (05/01/2027)',
    due_date: '2027-01-05',
    days_until: 8,
    overdue: false,
    amount_paise: 5000000,
    source_type: 'loan',
    source_id: 12,
    loan_id: 12,
    policy_id: null,
    asset_id: null,
    period: '2027-01-05',
    dismissed: false,
    dismissed_at: null,
  },
  {
    id: 2,
    occurred_at: '2026-12-28T02:30:00Z',
    kind: 'insurance_premium',
    item_key: 'insurance_premium:insurance_policy:7:2027-01-10',
    title: 'Term plan premium',
    summary: 'Term plan premium due in 13 days (10/01/2027)',
    due_date: '2027-01-10',
    days_until: 13,
    overdue: false,
    amount_paise: 1200000,
    source_type: 'insurance_policy',
    source_id: 7,
    loan_id: null,
    policy_id: 7,
    asset_id: null,
    period: '2027-01-10',
    dismissed: false,
    dismissed_at: null,
  },
];

const upcomingFixture = [
  {
    kind: 'emi',
    title: 'Home loan EMI',
    due_date: '2027-01-05',
    days_until: 8,
    overdue: false,
    amount_paise: 5000000,
    source_type: 'loan',
    source_id: 12,
    loan_id: 12,
    policy_id: null,
  },
  {
    kind: 'insurance_premium',
    title: 'Term plan premium',
    due_date: '2027-01-10',
    days_until: 13,
    overdue: false,
    amount_paise: 1200000,
    source_type: 'insurance_policy',
    source_id: 7,
    loan_id: null,
    policy_id: 7,
  },
];

test('dismiss notifications from bell popover, persist across reload, and restore on Notifications page', async ({
  page,
}) => {
  const dismissedKeys = new Set<string>();

  await page.route('**/api/v1/upcoming*', async (route) => {
    await route.fulfill({
      status: 200,
      contentType: 'application/json',
      body: JSON.stringify(upcomingFixture),
    });
  });

  await page.route('**/api/v1/notifications**', async (route) => {
    const url = new URL(route.request().url());
    if (url.pathname === '/api/v1/notifications/dismiss-all') {
      const body = route.request().postDataJSON() as { item_keys?: string[] } | null;
      const keys = body?.item_keys ?? initialNotifications.map((item) => item.item_key);
      for (const key of keys) dismissedKeys.add(key);
      await route.fulfill({
        status: 200,
        contentType: 'application/json',
        body: JSON.stringify({ dismissed_count: keys.length, item_keys: keys }),
      });
      return;
    }
    if (url.pathname.startsWith('/api/v1/notifications/') && url.pathname.endsWith('/dismiss')) {
      const parts = url.pathname.split('/');
      const key = decodeURIComponent(parts[parts.length - 2]);
      if (route.request().method() === 'POST') {
        dismissedKeys.add(key);
        await route.fulfill({
          status: 200,
          contentType: 'application/json',
          body: JSON.stringify({
            item_key: key,
            dismissed: true,
            dismissed_at: '2026-12-28T05:30:00Z',
          }),
        });
        return;
      }
      if (route.request().method() === 'DELETE') {
        dismissedKeys.delete(key);
        await route.fulfill({
          status: 200,
          contentType: 'application/json',
          body: JSON.stringify({
            item_key: key,
            dismissed: false,
            dismissed_at: null,
          }),
        });
        return;
      }
    }
    if (url.pathname === '/api/v1/notifications') {
      const includeDismissed = url.searchParams.get('include_dismissed') === 'true';
      const payload = initialNotifications
        .map((item) => ({
          ...item,
          dismissed: dismissedKeys.has(item.item_key),
          dismissed_at: dismissedKeys.has(item.item_key) ? '2026-12-28T05:30:00Z' : null,
        }))
        .filter((item) => includeDismissed || !item.dismissed);
      await route.fulfill({
        status: 200,
        contentType: 'application/json',
        body: JSON.stringify(payload),
      });
      return;
    }
    await route.continue();
  });

  await page.goto('/');
  const bell = page.getByRole('button', { name: /Notifications/ });
  await expect(bell).toContainText('2');

  await bell.click();
  const dialog = page.getByRole('dialog', { name: 'Notifications' });
  await expect(dialog).toBeVisible();
  await expect(dialog.getByRole('button', { name: 'Mark all as read' })).toBeVisible();

  // Dismiss the first notification and confirm focus stays inside the popover.
  await dialog.getByRole('button', { name: 'Dismiss Home loan EMI' }).click();
  await expect(dialog.getByText('Home loan EMI')).toHaveCount(0);
  await expect(bell).toContainText('1');
  await expect(dialog.getByRole('button', { name: 'Dismiss Term plan premium' })).toBeFocused();

  // Escape closes popover and returns focus to bell.
  await page.keyboard.press('Escape');
  await expect(dialog).toHaveCount(0);
  await expect(bell).toBeFocused();

  // Reload confirms dismissal persists from the server.
  await page.reload();
  await expect(page.getByRole('button', { name: /Notifications/ })).toContainText('1');

  // Navigate to Notifications page: dismissed item appears under Dismissed group.
  await page.goto('/notifications');
  const dismissedSection = page.getByRole('region', { name: 'Dismissed' });
  await expect(dismissedSection).toBeVisible();
  await expect(dismissedSection.getByText('Home loan EMI', { exact: true })).toBeVisible();

  // Restore moves it back to active notifications and updates badge count.
  await dismissedSection.getByRole('button', { name: 'Restore Home loan EMI' }).click();
  await expect(page.getByRole('region', { name: 'Dismissed' })).toHaveCount(0);
  await expect(page.getByRole('button', { name: /Notifications/ })).toContainText('2');

  // Mark all as read clears the popover and shows the caught-up empty state.
  await page.getByRole('button', { name: /Notifications/ }).click();
  const refreshedDialog = page.getByRole('dialog', { name: 'Notifications' });
  await refreshedDialog.getByRole('button', { name: 'Mark all as read' }).click();
  await expect(refreshedDialog.getByText('All caught up')).toBeVisible();
  await expect(page.getByRole('button', { name: 'Notifications' })).toHaveText('');
});
