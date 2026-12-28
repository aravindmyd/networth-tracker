import { apiPost, E2E_NAME, expect, test, uniqueSuffix } from './support';

test('desktop shows only the file picker when no camera is available', async ({ page }) => {
  await page.addInitScript(() => {
    Object.defineProperty(navigator, 'mediaDevices', {
      configurable: true,
      value: {
        enumerateDevices: async () => [],
      },
    });
  });
  const suffix = uniqueSuffix();
  const assetName = `Camera Desktop Asset ${suffix}`;
  const assetResponse = await apiPost(page, '/api/v1/assets', {
    category: 'cash',
    name: assetName,
    invested_paise: 100_000,
    current_value_paise: 100_000,
    owner_allocations: { [E2E_NAME]: 100 },
  });
  expect(assetResponse.ok(), await assetResponse.text()).toBeTruthy();
  const asset = (await assetResponse.json()) as { id: number };

  await page.goto(`/assets/${asset.id}`);
  await page
    .getByRole('tablist', { name: 'Asset sections' })
    .getByRole('tab', { name: 'Documents' })
    .click();
  await expect(page.getByRole('heading', { name: 'Media & documents' })).toBeVisible();

  await expect(page.getByRole('button', { name: 'Choose photos from device' })).toBeVisible();
  await expect(page.getByRole('button', { name: 'Take photo with camera' })).toHaveCount(0);
  await expect(page.locator('input[type="file"][capture="environment"]')).toHaveCount(0);
  const documents = page.getByRole('region', { name: 'Documents' });
  await expect(
    documents.getByRole('button', { name: 'Choose documents from device' }),
  ).toBeVisible();
  await expect(documents.getByRole('button', { name: 'Take photo with camera' })).toHaveCount(0);
});
