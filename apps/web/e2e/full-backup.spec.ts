import { readFileSync } from 'node:fs';
import type { Page } from '@playwright/test';
import {
  apiGetJson,
  apiPost,
  assertNoHorizontalOverflow,
  BASE_URL,
  E2E_NAME,
  expect,
  getCsrfToken,
  resolveKnownPassword,
  test,
  uniqueSuffix,
} from './support';

interface AssetRow {
  id: number;
  name: string;
}

interface MediaRow {
  id: number;
  original_name: string;
  url: string;
}

async function uploadFile(
  page: Page,
  path: string,
  file: { name: string; mimeType: string; buffer: Buffer },
) {
  const csrf = await getCsrfToken(page);
  return page.request.post(`${BASE_URL}${path}`, {
    headers: { 'X-CSRF-Token': csrf },
    multipart: { file },
  });
}

test('download and restore a full backup with images and documents', async ({
  page,
  playwright,
}, testInfo) => {
  const suffix = uniqueSuffix();
  const assetName = `Full Backup Asset ${suffix}`;
  const markerName = `After Backup ${suffix}`;
  const imageName = `backup-${suffix}.png`;
  const documentName = `backup-${suffix}.txt`;
  const password = await resolveKnownPassword(playwright);
  const pngBuffer = Buffer.from(
    'iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAQAAAC1HAwCAAAAC0lEQVR42mNk+A8AAQUBAScY42YAAAAASUVORK5CYII=',
    'base64',
  );

  const assetResponse = await apiPost(page, '/api/v1/assets', {
    category: 'cash',
    name: assetName,
    invested_paise: 100_000,
    current_value_paise: 100_000,
    owner_allocations: { [E2E_NAME]: 100 },
  });
  expect(assetResponse.ok(), await assetResponse.text()).toBeTruthy();
  const asset = (await assetResponse.json()) as AssetRow;

  const imageResponse = await uploadFile(page, `/api/v1/assets/${asset.id}/images`, {
    name: imageName,
    mimeType: 'image/png',
    buffer: pngBuffer,
  });
  expect(imageResponse.status(), await imageResponse.text()).toBe(200);
  const documentResponse = await uploadFile(
    page,
    `/api/v1/assets/${asset.id}/documents`,
    {
      name: documentName,
      mimeType: 'text/plain',
      buffer: Buffer.from('Full backup E2E document.\n'),
    },
  );
  expect(documentResponse.status(), await documentResponse.text()).toBe(200);
  const imagesBefore = await apiGetJson<MediaRow[]>(
    page,
    `/api/v1/assets/${asset.id}/images`,
  );
  const documentsBefore = await apiGetJson<MediaRow[]>(
    page,
    `/api/v1/assets/${asset.id}/documents`,
  );
  expect(imagesBefore.map((row) => row.original_name)).toEqual([imageName]);
  expect(documentsBefore.map((row) => row.original_name)).toEqual([documentName]);

  await page.goto('/settings#import-export');
  const section = page.locator('#import-export');
  await expect(section).toBeVisible();
  await expect(
    section.getByRole('heading', { name: 'Full backup (with images & documents)' }),
  ).toBeVisible();
  await expect(section).toContainText('archive up to 512 MB');
  await expect(section.getByRole('heading', { name: 'JSON backup (no media)' })).toBeVisible();
  await expect(section.getByRole('button', { name: 'Download JSON backup' })).toBeVisible();
  await expect(section.getByRole('tab', { name: /Backup/ })).toHaveAttribute(
    'aria-selected',
    'true',
  );
  await assertNoHorizontalOverflow(page, 'desktop full backup card');

  const downloadPromise = page.waitForEvent('download');
  await section.getByRole('button', { name: 'Download full backup' }).click();
  const download = await downloadPromise;
  expect(download.suggestedFilename()).toMatch(
    /^wealth-tracker-full-backup-\d{8}-\d{6}\.zip$/,
  );
  const zipPath = testInfo.outputPath('full-backup.zip');
  await download.saveAs(zipPath);
  const downloadedZip = readFileSync(zipPath);
  expect(downloadedZip.length).toBeGreaterThan(100);
  expect(downloadedZip.subarray(0, 2).toString('utf8')).toBe('PK');
  await expect(section.locator('.notice')).toContainText('Full backup download started');

  // Real server framing policy: only the download endpoint allows same-origin framing so
  // the hidden iframe can load its error documents; sibling paths stay unframeable.
  const framedResponse = await page.request.get(`${BASE_URL}/api/v1/backup/full`);
  expect(framedResponse.status()).toBe(200);
  expect(framedResponse.headers()['x-frame-options']).toBe('SAMEORIGIN');
  const siblingResponse = await page.request.get(`${BASE_URL}/api/v1/backup/full/config`);
  expect(siblingResponse.status()).toBe(200);
  expect(siblingResponse.headers()['x-frame-options']).toBe('DENY');

  // A post-preflight download failure is reported in the page (via the hidden iframe)
  // without navigating the main page to a raw JSON error document.
  let failedDownloadRequested = false;
  await page.route(
    (url) => url.pathname === '/api/v1/backup/full',
    async (route) => {
      failedDownloadRequested = true;
      await route.fulfill({
        status: 400,
        contentType: 'application/json',
        body: JSON.stringify({
          error: {
            code: 'domain_error',
            message: 'Simulated full backup download failure',
            details: null,
            request_id: 'req_e2e_full_backup',
          },
          detail: 'Simulated full backup download failure',
        }),
      });
    },
    { times: 1 },
  );
  await section.getByRole('button', { name: 'Download full backup' }).click();
  await expect(section.getByRole('alert')).toContainText(
    'Simulated full backup download failure',
  );
  await expect(section.locator('.notice')).toHaveCount(0);
  await expect(page).toHaveURL(/\/settings(?:#.*)?$/);
  expect(failedDownloadRequested).toBeTruthy();

  // Restore lives in its own focused tab alongside JSON restore.
  await section.getByRole('tab', { name: /Restore/ }).click();
  await expect(
    section.getByRole('heading', { name: 'Restore full backup (ZIP)' }),
  ).toBeVisible();
  await expect(section.getByRole('heading', { name: 'Import JSON backup (no media)' })).toBeVisible();
  await expect(page.locator('#import-file')).toBeAttached();
  await assertNoHorizontalOverflow(page, 'desktop restore panel');

  // Choose the downloaded archive, then exercise destructive confirmation validation.
  await page.locator('#full-restore-file').setInputFiles(zipPath);
  await section.getByRole('button', { name: 'Restore full backup' }).click();
  await expect(section.getByRole('alert')).toContainText('Type REPLACE exactly');
  await expect(page.locator('#full-restore-confirm')).toBeFocused();

  await page.locator('#full-restore-confirm').fill('replace');
  await page.locator('#full-restore-password').fill(password);
  await section.getByRole('button', { name: 'Restore full backup' }).click();
  await expect(section.getByRole('alert')).toContainText('Type REPLACE exactly');
  await expect(page.locator('#full-restore-confirm')).toBeFocused();

  await page.locator('#full-restore-confirm').fill('REPLACE');
  await page.locator('#full-restore-password').fill('WrongPassword#999');
  const wrongPasswordResponse = page.waitForResponse(
    (response) =>
      response.url().endsWith('/api/v1/restore/full') &&
      response.request().method() === 'POST',
  );
  await section.getByRole('button', { name: 'Restore full backup' }).click();
  expect((await wrongPasswordResponse).status()).toBe(400);
  await expect(section.getByRole('alert')).toContainText('Current password is incorrect');

  // Mutate the household so the restore has a visible ledger + file change.
  const csrf = await getCsrfToken(page);
  const deleteImage = await page.request.delete(
    `${BASE_URL}/api/v1/assets/${asset.id}/images/${imagesBefore[0].id}`,
    { headers: { 'X-CSRF-Token': csrf } },
  );
  expect(deleteImage.status()).toBe(200);
  const deleteDocument = await page.request.delete(
    `${BASE_URL}/api/v1/assets/${asset.id}/documents/${documentsBefore[0].id}`,
    { headers: { 'X-CSRF-Token': csrf } },
  );
  expect(deleteDocument.status()).toBe(200);
  const markerResponse = await apiPost(page, '/api/v1/assets', {
    category: 'cash',
    name: markerName,
    invested_paise: 50_000,
    current_value_paise: 50_000,
    owner_allocations: { [E2E_NAME]: 100 },
  });
  expect(markerResponse.ok(), await markerResponse.text()).toBeTruthy();

  await page.locator('#full-restore-confirm').fill('REPLACE');
  await page.locator('#full-restore-password').fill(password);
  await section.getByRole('button', { name: 'Restore full backup' }).click();

  // The page reloads household data and shows the restore summary notice. The response body
  // is covered by backend integration tests; E2E verifies the UI/data round trip directly.
  await expect(page.locator('#import-export .notice')).toContainText(
    'Full backup restored:',
    { timeout: 30_000 },
  );
  await expect(page.getByRole('heading', { name: 'Settings' })).toBeVisible();
  // The tab state resets to Backup after the post-restore reload, with the notice still visible.
  await expect(section.getByRole('tab', { name: /Backup/ })).toHaveAttribute(
    'aria-selected',
    'true',
  );

  const assetsAfter = await apiGetJson<AssetRow[]>(page, '/api/v1/assets?status=all');
  expect(assetsAfter.some((row) => row.name === markerName)).toBeFalsy();
  const restoredAsset = assetsAfter.find((row) => row.name === assetName);
  expect(restoredAsset).toBeTruthy();
  const imagesAfter = await apiGetJson<MediaRow[]>(
    page,
    `/api/v1/assets/${restoredAsset!.id}/images`,
  );
  expect(imagesAfter.map((row) => row.original_name)).toEqual([imageName]);
  expect((await page.request.get(`${BASE_URL}${imagesAfter[0].url}`)).status()).toBe(200);
  const documentsAfter = await apiGetJson<MediaRow[]>(
    page,
    `/api/v1/assets/${restoredAsset!.id}/documents`,
  );
  expect(documentsAfter.map((row) => row.original_name)).toEqual([documentName]);
  expect((await page.request.get(`${BASE_URL}${documentsAfter[0].url}`)).status()).toBe(
    200,
  );

  // Reloaded asset detail proves the UI renders the restored image and document.
  await page.goto(`/assets/${restoredAsset!.id}`);
  await expect(
    page.getByRole('heading', { name: assetName, exact: true }),
  ).toBeVisible();
  await page.locator('.detail-card', { hasText: 'Media & documents' }).click();
  await expect(page).toHaveURL(/#media$/);
  await expect(page.getByAltText(imageName)).toBeVisible();
  await expect(page.getByText(documentName, { exact: true })).toBeVisible();
});
