import { expect, test } from './support';

test('Add asset form sheet keeps Save visible, validates inline and restores focus on Escape', async ({
  page,
}) => {
  for (const viewport of [
    { width: 1440, height: 900 },
    { width: 390, height: 844 },
  ]) {
    await page.setViewportSize(viewport);
    await page.goto('/assets');
    await expect(page.getByRole('heading', { name: 'Assets' })).toBeVisible();

    const trigger = page.getByRole('button', { name: 'Add asset' }).first();
    await trigger.focus();
    await page.keyboard.press('Enter');

    const dialog = page.getByRole('dialog', { name: 'Add asset' });
    await expect(dialog).toBeVisible();
    const save = dialog.getByRole('button', { name: 'Add asset' });
    await expect(save).toBeVisible();

    const sheetBox = await dialog.boundingBox();
    const saveBox = await save.boundingBox();
    expect(sheetBox).not.toBeNull();
    expect(saveBox).not.toBeNull();
    if (viewport.width === 1440) {
      expect(sheetBox!.width).toBeGreaterThanOrEqual(480);
      expect(sheetBox!.width).toBeLessThanOrEqual(560);
      expect(sheetBox!.x + sheetBox!.width).toBeLessThanOrEqual(viewport.width + 1);
    } else {
      expect(sheetBox!.width).toBeGreaterThanOrEqual(viewport.width - 1);
      expect(sheetBox!.height).toBeGreaterThanOrEqual(viewport.height - 1);
    }
    expect(saveBox!.y).toBeGreaterThanOrEqual(0);
    expect(saveBox!.y + saveBox!.height).toBeLessThanOrEqual(viewport.height + 1);

    const bodyMetrics = await dialog.locator('.sheet-side-body').evaluate((element) => ({
      overflowY: getComputedStyle(element).overflowY,
      clientHeight: element.clientHeight,
      scrollHeight: element.scrollHeight,
      scrollTop: element.scrollTop,
    }));
    expect(bodyMetrics.overflowY).toBe('auto');
    expect(bodyMetrics.scrollTop).toBe(0);

    await expect(dialog.getByRole('button', { name: 'Add notes' })).toHaveAttribute(
      'aria-expanded',
      'false',
    );
    await expect(dialog.locator('#asset-notes')).toBeHidden();
    await expect(dialog.getByRole('button', { name: /Add details/ })).toHaveAttribute(
      'aria-expanded',
      'false',
    );
    await expect(dialog.locator('#asset-registration')).toBeHidden();

    await save.click();
    await expect(dialog.locator('#asset-name')).toBeFocused();
    await expect(dialog.locator('#asset-name')).toHaveAttribute('aria-invalid', 'true');
    await expect(dialog.locator('#asset-name')).toHaveAttribute(
      'aria-describedby',
      'asset-name-error',
    );
    await expect(dialog.locator('#asset-name-error')).toHaveText('Enter a name for the asset.');
    const errorBox = await dialog.locator('#asset-name-error').boundingBox();
    expect(errorBox).not.toBeNull();
    expect(errorBox!.y).toBeGreaterThanOrEqual(0);
    expect(errorBox!.y + errorBox!.height).toBeLessThanOrEqual(viewport.height);
    await expect(dialog.locator('#asset-invested')).toHaveAttribute('aria-invalid', 'true');
    await expect(dialog.locator('#asset-invested-error')).toContainText('property price');
    await expect(dialog.locator('.form-error-summary')).toContainText('highlighted fields');

    await page.keyboard.press('Escape');
    await expect(dialog).toBeHidden();
    await expect(trigger).toBeFocused();
  }
});

test('inline validation and Escape focus return work for loan, policy, business and snapshot sheets', async ({
  page,
}) => {
  await page.goto('/loans');
  const loanTrigger = page.getByRole('button', { name: 'Add loan' }).first();
  await loanTrigger.focus();
  await page.keyboard.press('Enter');
  let dialog = page.getByRole('dialog', { name: 'Add loan' });
  await expect(dialog).toBeVisible();
  await dialog.getByRole('button', { name: 'Add loan' }).click();
  await expect(dialog.locator('#loan-name')).toBeFocused();
  await expect(dialog.locator('#loan-name')).toHaveAttribute('aria-invalid', 'true');
  await expect(dialog.locator('#loan-name-error')).toHaveText('Enter a name for the loan.');
  await page.keyboard.press('Escape');
  await expect(dialog).toBeHidden();
  await expect(loanTrigger).toBeFocused();

  await page.goto('/insurance');
  const policyTrigger = page.getByRole('button', { name: 'Add policy' }).first();
  await policyTrigger.focus();
  await page.keyboard.press('Enter');
  dialog = page.getByRole('dialog', { name: 'Add policy' });
  await expect(dialog).toBeVisible();
  await dialog.getByRole('button', { name: 'Add policy' }).click();
  await expect(dialog.locator('#policy-name')).toBeFocused();
  await expect(dialog.locator('#policy-name')).toHaveAttribute('aria-invalid', 'true');
  await expect(dialog.locator('#policy-name-error')).toHaveText('Enter a name for the policy.');
  await expect(dialog.locator('#policy-premium')).toHaveAttribute('aria-invalid', 'true');
  await page.keyboard.press('Escape');
  await expect(dialog).toBeHidden();
  await expect(policyTrigger).toBeFocused();

  await page.goto('/businesses');
  const businessTrigger = page.getByRole('button', { name: 'Add business' }).first();
  await businessTrigger.focus();
  await page.keyboard.press('Enter');
  dialog = page.getByRole('dialog', { name: 'Add business' });
  await expect(dialog).toBeVisible();
  await expect(dialog.locator('#business-notes')).toBeHidden();
  await dialog.getByRole('button', { name: 'Add notes' }).click();
  await expect(dialog.locator('#business-notes')).toBeVisible();
  await dialog.getByRole('button', { name: 'Hide notes' }).click();
  await expect(dialog.locator('#business-notes')).toBeHidden();
  await dialog.getByRole('button', { name: 'Add business' }).click();
  await expect(dialog.locator('#business-name')).toBeFocused();
  await expect(dialog.locator('#business-name')).toHaveAttribute('aria-invalid', 'true');
  await expect(dialog.locator('#business-name-error')).toHaveText('Enter a name for the business.');
  await page.keyboard.press('Escape');
  await expect(dialog).toBeHidden();
  await expect(businessTrigger).toBeFocused();
  await expect(page).toHaveURL(/\/businesses$/);

  await page.goto('/history');
  const snapshotTrigger = page.getByRole('button', { name: 'Add snapshot' }).first();
  await snapshotTrigger.focus();
  await page.keyboard.press('Enter');
  dialog = page.getByRole('dialog', { name: 'Add snapshot' });
  await expect(dialog).toBeVisible();
  await dialog.locator('#snapshot-month').fill('');
  await dialog.getByRole('button', { name: 'Record snapshot' }).click();
  await expect(dialog.locator('#snapshot-month')).toBeFocused();
  await expect(dialog.locator('#snapshot-month')).toHaveAttribute('aria-invalid', 'true');
  await expect(dialog.locator('#snapshot-month-error')).toHaveText(
    'Choose a month for the snapshot.',
  );
  await page.keyboard.press('Escape');
  await expect(dialog).toBeHidden();
  await expect(snapshotTrigger).toBeFocused();
});

test('direct ?new=1 form sheet Escape restores focus to the page Add button', async ({ page }) => {
  for (const target of [
    { path: '/assets?new=1', dialog: 'Add asset', button: 'Add asset' },
    { path: '/loans?new=1', dialog: 'Add loan', button: 'Add loan' },
    { path: '/insurance?new=1', dialog: 'Add policy', button: 'Add policy' },
    { path: '/businesses?new=1', dialog: 'Add business', button: 'Add business' },
    { path: '/history?new=1', dialog: 'Add snapshot', button: 'Add snapshot' },
  ]) {
    await page.goto(target.path);
    const dialog = page.getByRole('dialog', { name: target.dialog });
    await expect(dialog).toBeVisible();
    await page.keyboard.press('Escape');
    await expect(dialog).toBeHidden();
    await expect(page.getByRole('button', { name: target.button }).first()).toBeFocused();
    await expect(page).not.toHaveURL(/new=1/);
  }
});
