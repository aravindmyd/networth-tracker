import { apiPost, E2E_NAME, expect, test, uniqueSuffix } from './support';

interface CreatedAsset {
  id: number;
}

test('business transaction removal uses ConfirmPanel with Escape and focus restoration', async ({
  page,
}) => {
  const suffix = uniqueSuffix();
  const businessName = `E2E Confirm Business ${suffix}`;
  const assetResponse = await apiPost(page, '/api/v1/assets', {
    category: 'business',
    name: businessName,
    invested_paise: 10_000_000,
    current_value_paise: 10_000_000,
    acquired_on: '2020-01-01',
    owner_allocations: { [E2E_NAME]: 100 },
  });
  expect(assetResponse.ok(), await assetResponse.text()).toBeTruthy();
  const asset = (await assetResponse.json()) as CreatedAsset;
  const transactionResponse = await apiPost(
    page,
    `/api/v1/assets/${asset.id}/business-transactions`,
    {
      kind: 'investment',
      amount_paise: 5_000_000,
      on: '2021-04-01',
      owner: E2E_NAME,
      note: 'E2E remove transaction',
    },
  );
  expect(transactionResponse.ok(), await transactionResponse.text()).toBeTruthy();

  await page.goto(`/businesses/${asset.id}#transactions`);
  await expect(page.getByRole('heading', { name: 'Transactions', level: 1 })).toBeVisible();
  await expect(page.locator('.pagehead')).toContainText(businessName);
  await expect(page.getByText('E2E remove transaction').first()).toBeVisible();
  const trigger = page.getByRole('button', { name: 'Actions for Investment on 2021-04-01' });
  await trigger.click();
  await page.getByRole('menuitem', { name: 'Remove transaction' }).click();

  const heading = page.getByRole('heading', { name: 'Remove this transaction?' });
  await expect(heading).toBeFocused();
  await expect(page.locator('.confirm-panel')).toContainText('This cannot be undone.');
  await page.keyboard.press('Escape');
  await expect(heading).toHaveCount(0);
  await expect(trigger).toBeFocused();

  await trigger.click();
  await page.getByRole('menuitem', { name: 'Remove transaction' }).click();
  await expect(heading).toBeFocused();
  await page.locator('.confirm-panel').getByRole('button', { name: 'Remove transaction' }).click();
  await expect(page.locator('.notice')).toContainText('Transaction removed.');
  await expect(page.getByText('E2E remove transaction')).toHaveCount(0);
});

test('document removal uses the shared row ConfirmPanel with Escape and focus restoration', async ({
  page,
}) => {
  const suffix = uniqueSuffix();
  const assetName = `E2E Confirmation Docs ${suffix}`;
  const documentName = `confirm-${suffix}.txt`;
  const assetResponse = await apiPost(page, '/api/v1/assets', {
    category: 'cash',
    name: assetName,
    invested_paise: 100_000,
    current_value_paise: 100_000,
    owner_allocations: { [E2E_NAME]: 100 },
  });
  expect(assetResponse.ok(), await assetResponse.text()).toBeTruthy();
  const asset = (await assetResponse.json()) as CreatedAsset;

  await page.goto(`/assets/${asset.id}`);
  await expect(page.getByRole('heading', { name: assetName, exact: true })).toBeVisible();
  await page.locator('.detail-card', { hasText: 'Media & documents' }).click();
  await expect(page).toHaveURL(/#media$/);
  await expect(page.getByRole('heading', { name: 'Media & documents' })).toBeVisible();

  const picker = page.locator('input[type="file"][accept*=".txt"]');
  await picker.setInputFiles({
    name: documentName,
    mimeType: 'text/plain',
    buffer: Buffer.from('Confirmation panel E2E document.\n'),
  });
  const row = page.locator('.document-row', { hasText: documentName });
  await expect(row).toBeVisible();
  const removeButton = row.getByRole('button', { name: `Remove ${documentName}` });
  await removeButton.click();

  const heading = page.getByRole('heading', { name: 'Remove this document?' });
  await expect(heading).toBeFocused();
  await expect(row.locator('.confirm-panel')).toBeVisible();
  await page.keyboard.press('Escape');
  await expect(heading).toHaveCount(0);
  await expect(removeButton).toBeFocused();

  await removeButton.click();
  await expect(heading).toBeFocused();
  await row.getByRole('button', { name: `Confirm remove ${documentName}` }).click();
  await expect(page.locator('.notice')).toContainText(`${documentName} removed.`);
  await expect(page.getByText(documentName, { exact: true })).toHaveCount(0);
});
