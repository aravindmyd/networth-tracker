import {
  E2E_EMAIL,
  E2E_NAME,
  expect,
  resolveKnownPassword,
  test,
} from './support';

test.describe('public auth pages', () => {
  test.use({ storageState: { cookies: [], origins: [] } });

  test('forgot and reset password pages validate without sending email', async ({ page }) => {
    await page.goto('/forgot-password');
    await expect(page.getByRole('heading', { name: 'Forgot password' })).toBeVisible();
    await page.locator('#forgot-email').fill('not-an-email');
    await page.getByRole('button', { name: 'Send reset link' }).click();
    await expect(page.getByRole('alert')).toHaveText('Enter a valid email address.');

    await page.goto('/reset-password?token=fake-e2e-token');
    await expect(page.getByRole('heading', { name: 'Reset password' })).toBeVisible();
    await page.locator('#reset-new-password').fill('RiverStone!Harbor#4827');
    await page.locator('#reset-confirm-password').fill('DifferentPass!2026');
    await page.getByRole('button', { name: 'Reset password' }).click();
    await expect(page.getByRole('alert')).toHaveText(
      'The new password and confirmation do not match.',
    );

    // Legacy query invite links from pre-fix builds still work client-side (while fragment
    // remains preferred); password mismatch is checked before any API call.
    await page.goto('/accept-invite?token=legacy-e2e-invite-token');
    await expect(page.getByRole('heading', { name: 'Accept invitation' })).toBeVisible();
    await page.locator('#accept-name').fill('Legacy Invitee');
    await page.locator('#accept-password').fill('RiverStone!Harbor#4827');
    await page.locator('#accept-confirm-password').fill('DifferentPass!2026');
    await page.getByRole('button', { name: 'Create account' }).click();
    await expect(page.getByRole('alert')).toHaveText(
      'The password and confirmation do not match.',
    );
  });

  test('wrong password errors, valid login and sign out', async ({ page, playwright }) => {
    const validPassword = await resolveKnownPassword(playwright);
    await page.goto('/login');
    await expect(page.getByRole('heading', { name: 'Sign in' })).toBeVisible();

    await page.locator('#login-email').fill(E2E_EMAIL);
    await page.locator('#login-password').fill('DefinitelyWrong!999');
    await page.getByRole('button', { name: 'Sign in' }).click();
    await expect(page.getByRole('alert')).toHaveText(
      'That email and password do not match. Try again.',
    );

    await page.locator('#login-password').fill(validPassword);
    await page.getByRole('button', { name: 'Sign in' }).click();
    await expect(page).toHaveURL(/\/$/);
    await expect(page.getByRole('heading', { name: 'Dashboard' })).toBeVisible();
    await expect(page.locator('.sidebar-name')).toHaveText(E2E_NAME);

    await page.getByRole('button', { name: 'Account menu' }).click();
    await page.getByRole('menuitem', { name: 'Sign out' }).click();
    await expect(page).toHaveURL(/\/login$/);
    await expect(page.getByRole('heading', { name: 'Sign in' })).toBeVisible();

    await page.goto('/assets');
    await expect(page).toHaveURL(/\/login$/);
    await expect(page.getByRole('heading', { name: 'Sign in' })).toBeVisible();
  });
});
