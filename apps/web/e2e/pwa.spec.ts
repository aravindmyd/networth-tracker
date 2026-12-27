import {
  attachPageDiagnostics,
  BASE_URL,
  expect,
  freshContext,
  test,
} from './support';

interface ManifestIcon {
  src: string;
  sizes: string;
  type: string;
  purpose?: string;
}

interface WebAppManifest {
  id?: string;
  name: string;
  short_name: string;
  start_url: string;
  scope: string;
  display: string;
  icons: ManifestIcon[];
  shortcuts?: Array<{ name: string; url: string }>;
}

test('manifest link resolves and service worker registers', async ({ browser }) => {
  const context = await freshContext(browser, { serviceWorkers: 'allow' });
  try {
    const page = await context.newPage();
    const diagnostics = attachPageDiagnostics(page);

    const loginResponse = await page.goto('/login');
    expect(loginResponse?.ok()).toBeTruthy();

    const manifestHref = await page.locator('link[rel="manifest"]').getAttribute('href');
    expect(manifestHref).toBeTruthy();
    const manifestUrl = new URL(manifestHref!, page.url()).href;
    expect(new URL(manifestUrl).origin).toBe(new URL(page.url()).origin);

    const manifestResponse = await page.request.get(manifestUrl);
    expect(
      manifestResponse.ok(),
      `manifest request failed with ${manifestResponse.status()}`,
    ).toBeTruthy();
    expect(manifestResponse.headers()['content-type'] ?? '').toMatch(
      /manifest\+json|application\/json/i,
    );
    const manifest = (await manifestResponse.json()) as WebAppManifest;
    expect(manifest.name).toBe('Wealth Tracker');
    expect(manifest.short_name).toBe('Wealth');
    expect(manifest.start_url).toBe('./');
    expect(manifest.scope).toBe('./');
    expect(manifest.display).toBe('standalone');
    expect(manifest.icons.length).toBeGreaterThanOrEqual(4);
    expect(manifest.shortcuts?.map((shortcut) => shortcut.name)).toEqual([
      'Add asset',
      'Dashboard',
    ]);

    for (const icon of manifest.icons) {
      const iconUrl = new URL(icon.src, manifestUrl).href;
      const iconResponse = await page.request.get(iconUrl);
      expect(iconResponse.ok(), `icon ${icon.src} failed to load`).toBeTruthy();
      expect(iconResponse.headers()['content-type'] ?? '').toContain(icon.type);
      expect((await iconResponse.body()).length).toBeGreaterThan(0);
    }

    const startUrl = new URL(manifest.start_url, manifestUrl).href;
    expect(startUrl).toBe(new URL('./', BASE_URL).href);
    const startResponse = await page.request.get(startUrl);
    expect(startResponse.ok(), `start_url ${startUrl} failed to load`).toBeTruthy();
    expect(startResponse.headers()['content-type'] ?? '').toContain('text/html');

    const registration = await page.evaluate(async () => {
      if (!('serviceWorker' in navigator)) {
        throw new Error('Service workers are not supported');
      }
      const timeout = new Promise<never>((_, reject) => {
        window.setTimeout(
          () => reject(new Error('Timed out waiting for service worker activation')),
          20_000,
        );
      });
      const ready = navigator.serviceWorker.ready.then(async (reg) => {
        const active = reg.active;
        if (active && active.state !== 'activated') {
          await new Promise<void>((resolve, reject) => {
            const timer = window.setTimeout(
              () => reject(new Error('Timed out waiting for active service worker state')),
              15_000,
            );
            const check = () => {
              if (active.state === 'activated') {
                window.clearTimeout(timer);
                resolve();
              }
            };
            active.addEventListener('statechange', check);
            check();
          });
        }
        return {
          scope: reg.scope,
          scriptURL: reg.active?.scriptURL ?? '',
          state: reg.active?.state ?? '',
        };
      });
      return Promise.race([ready, timeout]);
    });

    expect(registration.state).toBe('activated');
    expect(new URL(registration.scriptURL).pathname).toBe('/sw.js');
    expect(registration.scope).toBe(new URL('./', BASE_URL).href);
    expect(diagnostics.errors, diagnostics.errors.join('\n')).toEqual([]);
  } finally {
    await context.close();
  }
});
