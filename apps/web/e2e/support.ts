import {
  expect,
  test as base,
  type APIRequestContext,
  type APIResponse,
  type Browser,
  type BrowserContext,
  type Locator,
  type Page,
} from '@playwright/test';
import path from 'node:path';
import { fileURLToPath } from 'node:url';

const e2eDir = path.dirname(fileURLToPath(import.meta.url));

export const AUTH_STATE_PATH = path.join(e2eDir, '.auth', 'state.json');
export const BASE_URL = process.env.WT_E2E_BASE_URL ?? 'http://127.0.0.1:8000';

export const E2E_HOUSEHOLD = 'E2E Household';
export const E2E_NAME = 'Aarav';
export const E2E_EMAIL = 'e2e-owner@example.com';
export const E2E_PASSWORD = 'RiverStone!4827';
export const E2E_CHANGED_PASSWORD = 'SilverMaple#9361';
export const E2E_MCP_TOKEN = process.env.WT_E2E_MCP_TOKEN ?? '';

export interface PageDiagnostics {
  errors: string[];
}

export interface FreshPageHandle {
  context: BrowserContext;
  page: Page;
  diagnostics: PageDiagnostics;
  close: () => Promise<void>;
}

/** Abort every request outside the single-port test origin so no external service is contacted. */
export async function blockExternalRequests(
  context: BrowserContext,
  baseURL: string = BASE_URL,
): Promise<void> {
  const allowedOrigin = new URL(baseURL).origin;
  await context.route('**/*', async (route) => {
    const requestURL = route.request().url();
    if (!/^https?:/i.test(requestURL)) {
      await route.continue();
      return;
    }
    if (new URL(requestURL).origin === allowedOrigin) {
      await route.continue();
      return;
    }
    await route.abort('blockedbyclient');
  });
}

/** Create an extra browser context with the same offline/timezone/network guardrails. */
export async function freshContext(
  browser: Browser,
  options: Parameters<Browser['newContext']>[0] = {},
): Promise<BrowserContext> {
  const context = await browser.newContext({
    baseURL: BASE_URL,
    serviceWorkers: 'block',
    timezoneId: 'Asia/Kolkata',
    storageState: { cookies: [], origins: [] },
    ...options,
  });
  await blockExternalRequests(context);
  return context;
}

function sameOrigin(url: string, origin: string): boolean {
  try {
    return new URL(url).origin === origin;
  } catch {
    return false;
  }
}

/**
 * Collect uncaught page errors, console errors (excluding blocked external font noise and expected
 * 4xx API validation/resource responses) and unexpected same-origin 5xx responses.
 */
export function attachPageDiagnostics(page: Page, baseURL: string = BASE_URL): PageDiagnostics {
  const origin = new URL(baseURL).origin;
  const diagnostics: PageDiagnostics = { errors: [] };

  page.on('pageerror', (error) => {
    diagnostics.errors.push(`pageerror: ${error.stack ?? error.message}`);
  });
  page.on('console', (message) => {
    if (message.type() !== 'error') return;
    const text = message.text();
    const locationUrl = message.location()?.url ?? '';
    if (
      (locationUrl && /^https?:/i.test(locationUrl) && !sameOrigin(locationUrl, origin)) ||
      /fonts\.(googleapis|gstatic)\.com/i.test(text) ||
      /fonts\.(googleapis|gstatic)\.com/i.test(locationUrl) ||
      /net::ERR_BLOCKED_BY_CLIENT/i.test(text)
    ) {
      return;
    }
    // 4xx API responses are deliberately exercised by auth/validation and empty metal-rate
    // states; 5xx responses are collected separately below and are never ignored.
    if (/Failed to load resource: the server responded with a status of 4\d\d\b/i.test(text)) {
      return;
    }
    diagnostics.errors.push(
      `console.error: ${text}${locationUrl ? ` (${locationUrl})` : ''}`,
    );
  });
  page.on('response', (response) => {
    if (response.status() >= 500 && sameOrigin(response.url(), origin)) {
      diagnostics.errors.push(
        `http ${response.status()}: ${response.request().method()} ${response.url()}`,
      );
    }
  });
  return diagnostics;
}

export async function openFreshPage(
  browser: Browser,
  options: Parameters<Browser['newContext']>[0] = {},
): Promise<FreshPageHandle> {
  const context = await freshContext(browser, options);
  try {
    const page = await context.newPage();
    const diagnostics = attachPageDiagnostics(page);
    return {
      context,
      page,
      diagnostics,
      close: () => context.close(),
    };
  } catch (error) {
    await context.close();
    throw error;
  }
}

export function expectNoPageDiagnostics(diagnostics: PageDiagnostics, label: string): void {
  expect(
    diagnostics.errors,
    `${label} console/page/5xx errors:\n${diagnostics.errors.join('\n')}`,
  ).toEqual([]);
}

export const test = base.extend({
  context: async ({ context }, use) => {
    await blockExternalRequests(context);
    await use(context);
  },
  page: async ({ page }, use, testInfo) => {
    const diagnostics = attachPageDiagnostics(page);
    await use(page);
    if (diagnostics.errors.length > 0) {
      await testInfo.attach('page-diagnostics', {
        body: diagnostics.errors.join('\n\n'),
        contentType: 'text/plain',
      });
      throw new Error(`Page diagnostics errors:\n${diagnostics.errors.join('\n')}`);
    }
  },
});

export { expect };

export function uniqueSuffix(): string {
  return Math.random().toString(36).slice(2, 8);
}

/** Indian-grouped rupee formatter mirroring apps/web/src/format.ts for UI/API comparisons. */
export function formatInr(paise: number): string {
  const amount = Math.trunc(paise);
  const sign = amount < 0 ? '-' : '';
  const abs = Math.abs(amount);
  const rupees = Math.floor(abs / 100);
  const fraction = abs % 100;
  const digits = String(rupees);
  let grouped = digits;
  if (digits.length > 3) {
    const head = digits.slice(0, -3);
    const tail = digits.slice(-3);
    const groups: string[] = [];
    let rest = head;
    while (rest.length > 0) {
      groups.push(rest.slice(-2));
      rest = rest.slice(0, -2);
    }
    groups.reverse();
    grouped = [...groups, tail].join(',');
  }
  if (fraction !== 0) return `${sign}₹${grouped}.${String(fraction).padStart(2, '0')}`;
  return `${sign}₹${grouped}`;
}

/** Whole-rupee summary formatter mirroring formatInrSummary in apps/web/src/format.ts. */
export function formatInrSummary(paise: number): string {
  const amount = Math.trunc(paise);
  const rupees = Math.floor((Math.abs(amount) + 50) / 100);
  if (rupees === 0) return '₹0';
  return formatInr(Math.sign(amount) * rupees * 100);
}

export async function getCsrfToken(page: Page): Promise<string> {
  const cookies = await page.context().cookies();
  const token = cookies.find((cookie) => cookie.name === 'wt_csrf')?.value;
  if (!token) throw new Error('wt_csrf cookie not found');
  return token;
}

/** POST against the test app using the signed-in browser context (cookie + CSRF). */
export async function apiPost(
  page: Page,
  pathName: string,
  data: unknown,
): Promise<APIResponse> {
  const csrf = await getCsrfToken(page);
  return page.request.post(`${BASE_URL}${pathName}`, {
    headers: { 'X-CSRF-Token': csrf },
    data,
  });
}

export async function apiGetJson<T>(page: Page, pathName: string): Promise<T> {
  const response = await page.request.get(`${BASE_URL}${pathName}`);
  if (!response.ok()) {
    throw new Error(`GET ${pathName} failed: ${response.status()} ${await response.text()}`);
  }
  return (await response.json()) as T;
}

/** Resolve whichever of the two known test passwords is currently active. */
export interface RequestContextFactory {
  request: {
    newContext(options?: { baseURL?: string }): Promise<APIRequestContext>;
  };
}

export async function resolveKnownPassword(playwright: RequestContextFactory): Promise<string> {
  const api = await playwright.request.newContext({ baseURL: BASE_URL });
  try {
    for (const password of [E2E_PASSWORD, E2E_CHANGED_PASSWORD]) {
      const response = await api.post('/api/v1/auth/login', {
        data: { email: E2E_EMAIL, password },
      });
      if (response.ok()) return password;
    }
    throw new Error('Could not sign in with either known E2E password');
  } finally {
    await api.dispose();
  }
}

export async function assertNoHorizontalOverflow(page: Page, label: string): Promise<void> {
  const dimensions = await page.evaluate(() => ({
    innerWidth: window.innerWidth,
    scrollWidth: Math.max(
      document.documentElement.scrollWidth,
      document.body.scrollWidth,
    ),
  }));
  expect(
    dimensions.scrollWidth,
    `${label} horizontal overflow (${dimensions.scrollWidth} > ${dimensions.innerWidth})`,
  ).toBeLessThanOrEqual(dimensions.innerWidth + 1);
}

/** Assert visible summary values and labels are not clipped or overlapping. */
export async function assertNoStatCardOverflow(page: Page, label: string): Promise<void> {
  const issues = await page.evaluate(() => {
    const horizontal = [
      ...document.querySelectorAll<HTMLElement>('.stat-card-value, .stat-card-label, .detail-big'),
    ]
      .filter((element) => element.getClientRects().length > 0)
      .map((element) => ({
        selector: element.className,
        text: element.textContent?.trim() ?? '',
        scrollWidth: element.scrollWidth,
        clientWidth: element.clientWidth,
      }))
      .filter((item) => item.scrollWidth > item.clientWidth + 1);

    const labels = [...document.querySelectorAll<HTMLElement>('.stat-card')]
      .map((card) => {
        const labelEl = card.querySelector<HTMLElement>('.stat-card-label');
        const valueEl = card.querySelector<HTMLElement>('.stat-card-value');
        if (
          !labelEl ||
          !valueEl ||
          labelEl.getClientRects().length === 0 ||
          valueEl.getClientRects().length === 0
        ) {
          return null;
        }
        const range = document.createRange();
        range.selectNodeContents(labelEl);
        const textRects = [...range.getClientRects()];
        const textBottom = textRects.length
          ? Math.max(...textRects.map((rect) => rect.bottom))
          : labelEl.getBoundingClientRect().bottom;
        const valueTop = valueEl.getBoundingClientRect().top;
        const verticalClip = labelEl.scrollHeight > labelEl.clientHeight + 1;
        const overlapsValue =
          textBottom > valueTop + 0.5 ||
          labelEl.getBoundingClientRect().bottom > valueTop + 0.5;
        if (!verticalClip && !overlapsValue) return null;
        return {
          selector: 'stat-card-label',
          text: labelEl.textContent?.trim() ?? '',
          verticalClip,
          overlapsValue,
          textBottom,
          valueTop,
        };
      })
      .filter(Boolean);

    return [...horizontal, ...labels];
  });
  expect(issues, `${label} clipped or overlapping summary values or labels`).toEqual([]);
}

/** Assert one-line headers, matching header/cell alignment and right-aligned numeric columns. */
export async function assertTableHeaderLayout(
  page: Page,
  tableSelector: string,
  label: string,
  options: { numericHeaders?: string[] } = {},
): Promise<void> {
  const tableLocator = page.locator(tableSelector);
  await expect(tableLocator, `${label}: table ${tableSelector} should be visible`).toBeVisible();
  await expect(
    tableLocator.locator('tbody tr').first(),
    `${label}: table ${tableSelector} should have a visible row`,
  ).toBeVisible();
  const result = await page.evaluate(
    (
      selector,
    ): {
      missing: boolean;
      wraps: { text: string; lines: number }[];
      columns: {
        index: number;
        header: string;
        headerAlign: string;
        cellAlign: string | null;
        numericClass: boolean;
      }[];
      headerHeights: number[];
    } => {
      const table = document.querySelector<HTMLTableElement>(selector);
      if (!table) return { missing: true, wraps: [], columns: [], headerHeights: [] };
      const isVisible = (element: Element) =>
        (element as HTMLElement).getClientRects().length > 0;
      const normalizeAlign = (value: string) => {
        if (value === 'start') return 'left';
        if (value === 'end') return 'right';
        return value;
      };
      const headCells = Array.from(table.querySelectorAll<HTMLTableCellElement>('thead th'));
      const bodyRow = Array.from(table.querySelectorAll<HTMLTableRowElement>('tbody tr')).find(
        isVisible,
      );
      const wraps: { text: string; lines: number }[] = [];
      for (const th of headCells) {
        const text =
          (th.textContent ?? '').trim() ||
          th.querySelector('[aria-label]')?.getAttribute('aria-label') ||
          '';
        const lineTops = new Set<number>();
        const walker = document.createTreeWalker(th, NodeFilter.SHOW_TEXT);
        let node = walker.nextNode();
        while (node) {
          const parentHidden = node.parentElement?.closest('[aria-hidden="true"]');
          if (!parentHidden && (node.textContent ?? '').trim().length > 0) {
            const range = document.createRange();
            range.selectNodeContents(node);
            for (const rect of Array.from(range.getClientRects())) {
              if (rect.width > 0 && rect.height > 0) {
                lineTops.add(Math.round(rect.top));
              }
            }
          }
          node = walker.nextNode();
        }
        if (lineTops.size > 1) wraps.push({ text, lines: lineTops.size });
      }
      const columns = headCells.map((th, index) => {
        const td = bodyRow?.children[index] as HTMLTableCellElement | undefined;
        const clone = th.cloneNode(true) as HTMLElement;
        for (const hidden of Array.from(clone.querySelectorAll('[aria-hidden="true"]'))) {
          hidden.remove();
        }
        return {
          index,
          header: (clone.textContent ?? '').trim(),
          headerAlign: normalizeAlign(getComputedStyle(th).textAlign),
          cellAlign: td ? normalizeAlign(getComputedStyle(td).textAlign) : null,
          numericClass: th.classList.contains('num'),
        };
      });
      return {
        missing: false,
        wraps,
        columns,
        headerHeights: headCells.map((th) => Math.round(th.getBoundingClientRect().height)),
      };
    },
    tableSelector,
  );

  expect(result.missing, `${label}: table ${tableSelector} not found`).toBe(false);
  expect(result.wraps, `${label}: wrapped table headers`).toEqual([]);
  expect(result.headerHeights.length, `${label}: no table headers found`).toBeGreaterThan(0);
  expect(
    Math.max(...result.headerHeights) - Math.min(...result.headerHeights),
    `${label}: header row heights should match one-line headers`,
  ).toBeLessThanOrEqual(1);
  for (const column of result.columns) {
    const columnName = column.header || `column ${column.index + 1}`;
    expect(column.cellAlign, `${label}: ${columnName} has no body cell`).not.toBeNull();
    expect(
      column.headerAlign,
      `${label}: header and body alignment differ for ${columnName}`,
    ).toBe(column.cellAlign);
    if (column.numericClass) {
      expect(column.headerAlign, `${label}: numeric header ${columnName} should be right`).toBe(
        'right',
      );
      expect(column.cellAlign, `${label}: numeric cells for ${columnName} should be right`).toBe(
        'right',
      );
    }
  }
  for (const header of options.numericHeaders ?? []) {
    const column = result.columns.find((item) => item.header === header);
    expect(column, `${label}: missing numeric column ${header}`).toBeDefined();
    expect(column?.headerAlign, `${label}: ${header} header should be right`).toBe('right');
    expect(column?.cellAlign, `${label}: ${header} cells should be right`).toBe('right');
  }
}

/** Open a row or card ActionMenu and assert the menuitem labels and order. */
export async function expectRowMenuActions(
  page: Page,
  trigger: Locator,
  expected: string[],
  label: string,
  options: { dangerLast?: boolean } = {},
): Promise<void> {
  await trigger.click();
  const menu = page.getByRole('menu');
  await expect(menu, `${label}: action menu should open`).toBeVisible();
  const items = menu.getByRole('menuitem');
  const labels = (await items.allTextContents()).map((text) => text.trim());
  expect(labels, `${label}: row menu actions and order`).toEqual(expected);
  if (options.dangerLast) {
    await expect(items.last(), `${label}: danger action should be last`).toHaveClass(/is-danger/);
  }
  await page.keyboard.press('Escape');
  await expect(menu).toBeHidden();
}
