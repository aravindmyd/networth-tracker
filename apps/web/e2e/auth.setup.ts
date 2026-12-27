import { mkdir } from 'node:fs/promises';
import path from 'node:path';
import {
  AUTH_STATE_PATH,
  E2E_EMAIL,
  E2E_HOUSEHOLD,
  E2E_NAME,
  E2E_PASSWORD,
  expect,
  test,
} from './support';

test('register the first household and persist the signed-in session', async ({ page }) => {
  await page.goto('/register');
  await expect(page.getByRole('heading', { name: 'Create your household' })).toBeVisible();
  await page.locator('#register-household').fill(E2E_HOUSEHOLD);
  await page.locator('#register-name').fill(E2E_NAME);
  await page.locator('#register-email').fill(E2E_EMAIL);
  await page.locator('#register-password').fill(E2E_PASSWORD);
  await page.getByRole('button', { name: 'Create account' }).click();

  const outcome = await Promise.race([
    page
      .waitForURL((url) => url.pathname === '/', { timeout: 15_000 })
      .then(() => 'dashboard'),
    page
      .getByRole('alert')
      .waitFor({ state: 'visible', timeout: 15_000 })
      .then(() => 'alert'),
  ]);

  if (outcome === 'alert') {
    const alertText = await page.getByRole('alert').innerText();
    if (!/already exists/i.test(alertText)) {
      throw new Error(`Registration failed: ${alertText}`);
    }
    // Setup retry after the first household already exists: sign in with the known account.
    await page.goto('/login');
    await page.locator('#login-email').fill(E2E_EMAIL);
    await page.locator('#login-password').fill(E2E_PASSWORD);
    await page.getByRole('button', { name: 'Sign in' }).click();
  }

  await expect(page).toHaveURL(/\/$/);
  await expect(page.getByRole('heading', { name: 'Dashboard' })).toBeVisible();
  await expect(page.locator('.sidebar-name')).toHaveText(E2E_NAME);

  await mkdir(path.dirname(AUTH_STATE_PATH), { recursive: true });
  await page.context().storageState({ path: AUTH_STATE_PATH });
});
