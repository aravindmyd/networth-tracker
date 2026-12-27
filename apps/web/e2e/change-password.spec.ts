import {
  BASE_URL,
  E2E_CHANGED_PASSWORD,
  E2E_EMAIL,
  E2E_PASSWORD,
  expect,
  expectNoPageDiagnostics,
  openFreshPage,
  resolveKnownPassword,
  test,
} from './support';

test('change password and sign in with the new password', async ({
  page,
  browser,
  playwright,
}) => {
  const current = await resolveKnownPassword(playwright);
  const next = current === E2E_PASSWORD ? E2E_CHANGED_PASSWORD : E2E_PASSWORD;

  await page.goto('/settings');
  await expect(page.getByRole('heading', { name: 'Settings' })).toBeVisible();
  await page
    .getByRole('navigation', { name: 'Settings sections' })
    .getByRole('link', { name: 'Change password' })
    .click();
  await expect(page).toHaveURL(/\/settings#change-password$/);
  const section = page.locator('#change-password');
  await expect(section).toBeVisible();

  await page.locator('#current-password').fill(current);
  await page.locator('#new-password').fill(next);
  await page.locator('#confirm-password').fill(next);
  const changeResponse = page.waitForResponse(
    (response) =>
      response.url().endsWith('/api/v1/auth/password') &&
      response.request().method() === 'POST',
  );
  await section.getByRole('button', { name: 'Change password' }).click();
  expect((await changeResponse).ok()).toBeTruthy();
  const notice = section.getByRole('status');
  await expect(notice).toContainText(
    'Password changed. Other signed-in sessions have been signed out.',
  );

  const fresh = await openFreshPage(browser);
  try {
    const freshPage = fresh.page;
    await freshPage.goto('/login');
    await freshPage.locator('#login-email').fill(E2E_EMAIL);
    await freshPage.locator('#login-password').fill(current);
    await freshPage.getByRole('button', { name: 'Sign in' }).click();
    await expect(freshPage.getByRole('alert')).toHaveText(
      'That email and password do not match. Try again.',
    );
    await freshPage.locator('#login-password').fill(next);
    await freshPage.getByRole('button', { name: 'Sign in' }).click();
    await expect(freshPage).toHaveURL(/\/$/);
    await expect(freshPage.getByRole('heading', { name: 'Dashboard' })).toBeVisible();
    expectNoPageDiagnostics(fresh.diagnostics, 'fresh login page');
  } finally {
    await fresh.close();
  }

  if (next !== E2E_PASSWORD) {
    await page.locator('#current-password').fill(next);
    await page.locator('#new-password').fill(E2E_PASSWORD);
    await page.locator('#confirm-password').fill(E2E_PASSWORD);
    const restoreResponse = page.waitForResponse(
      (response) =>
        response.url().endsWith('/api/v1/auth/password') &&
        response.request().method() === 'POST',
    );
    await section.getByRole('button', { name: 'Change password' }).click();
    expect((await restoreResponse).ok()).toBeTruthy();
    await expect(notice).toContainText('Password changed.');
  }

  const verifier = await playwright.request.newContext({ baseURL: BASE_URL });
  try {
    const login = await verifier.post('/api/v1/auth/login', {
      data: { email: E2E_EMAIL, password: E2E_PASSWORD },
    });
    expect(login.ok()).toBeTruthy();
  } finally {
    await verifier.dispose();
  }
});
