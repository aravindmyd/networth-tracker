import { readFileSync } from 'node:fs';
import test from 'node:test';
import assert from 'node:assert/strict';

const html = readFileSync(new URL('../index.html', import.meta.url), 'utf8');
const css = readFileSync(new URL('../src/theme.css', import.meta.url), 'utf8');
const manifest = JSON.parse(
  readFileSync(new URL('../public/manifest.webmanifest', import.meta.url), 'utf8'),
);

function normalize(text) {
  return text.replace(/\s+/g, ' ').trim();
}

function ruleBlocks(pattern) {
  return [...css.matchAll(pattern)].map((match) => normalize(match[0]));
}

function expectRule(blocks, snippets, label) {
  assert.ok(blocks.length > 0, `missing CSS rule for ${label}`);
  assert.ok(
    blocks.some((block) => snippets.every((snippet) => block.includes(snippet))),
    `${label} should include ${snippets.join(', ')}; found: ${blocks.join(' | ')}`,
  );
}

test('viewport meta enables viewport-fit=cover and keeps install metadata', () => {
  const viewport = html.match(/<meta\s+name="viewport"\s+content="([^"]+)"/);
  assert.ok(viewport, 'missing viewport meta');
  assert.match(viewport[1], /width=device-width/);
  assert.match(viewport[1], /viewport-fit=cover/);
  assert.match(html, /<meta\s+name="apple-mobile-web-app-capable"\s+content="yes"/);
  assert.match(html, /<meta\s+name="apple-mobile-web-app-status-bar-style"\s+content="default"/);
  assert.match(html, /<meta\s+name="theme-color"\s+content="#FFFFFF"/);
  assert.match(html, /<link\s+rel="manifest"\s+href="%BASE_URL%manifest\.webmanifest"/);
});

test('theme color matches the manifest and white header', () => {
  assert.equal(manifest.display, 'standalone');
  assert.equal(manifest.theme_color.toUpperCase(), '#FFFFFF');
  assert.equal(manifest.background_color.toUpperCase(), '#FFFFFF');
  assert.match(css, /\.topbar\s*\{[^}]*background:\s*rgba\(255,\s*255,\s*255,\s*0\.97\)/s);
});

test('mobile shell safe areas keep original padding values as non-zero fallbacks', () => {
  const layout = ruleBlocks(/\.layout\s*\{[^}]*\}/g);
  expectRule(
    layout,
    ['--safe-top: max(0px, env(safe-area-inset-top, 0px))'],
    'layout safe-top variable',
  );

  const root = ruleBlocks(/:root\s*\{[^}]*\}/g);
  expectRule(
    root,
    ['--mobile-topbar-height: 105px'],
    'R-07 two-row mobile topbar height token',
  );

  const topbar = ruleBlocks(/\.topbar\s*\{[^}]*\}/g);
  expectRule(
    topbar,
    [
      'height: calc(var(--header-height) + var(--safe-top))',
      'padding: var(--safe-top) max(24px, env(safe-area-inset-right, 0px)) 0 max(24px, env(safe-area-inset-left, 0px))',
    ],
    'desktop topbar safe areas',
  );
  expectRule(
    topbar,
    ['padding: var(--safe-top) max(16px, env(safe-area-inset-right, 0px)) 0 max(16px, env(safe-area-inset-left, 0px))'],
    'tablet topbar safe areas (<=1024px)',
  );
  expectRule(
    topbar,
    [
      'min-height: var(--mobile-topbar-height)',
      'grid-template-areas: "brand actions" "scope scope"',
      'padding: calc(var(--space-2) + var(--safe-top)) max(var(--page-inset), env(safe-area-inset-right, 0px)) var(--space-2) max(var(--page-inset), env(safe-area-inset-left, 0px))',
    ],
    'R-07 two-row mobile topbar safe areas (<=768px)',
  );

  const sidebar = ruleBlocks(/\.sidebar\s*\{[^}]*\}/g);
  expectRule(
    sidebar,
    [
      'padding: max(18px, var(--safe-top)) max(14px, env(safe-area-inset-right, 0px)) max(16px, env(safe-area-inset-bottom, 0px)) max(14px, env(safe-area-inset-left, 0px))',
    ],
    'sidebar safe areas share --safe-top and preserve 18px/14px/16px padding',
  );

  const page = ruleBlocks(/\.page\s*\{[^}]*\}/g);
  expectRule(
    page,
    ['padding: 24px max(24px, env(safe-area-inset-right, 0px)) 24px max(24px, env(safe-area-inset-left, 0px))'],
    'base page horizontal safe areas (also covers 769px-1024px)',
  );
  expectRule(
    page,
    ['padding: 16px max(16px, env(safe-area-inset-right, 0px)) 16px max(16px, env(safe-area-inset-left, 0px))'],
    'mobile page horizontal safe areas preserve 16px padding',
  );

  const mnav = ruleBlocks(/\.mnav\s*\{[^}]*\}/g);
  expectRule(
    mnav,
    [
      'padding: 5px max(8px, env(safe-area-inset-right, 0px)) calc(5px + max(0px, env(safe-area-inset-bottom, 0px))) max(8px, env(safe-area-inset-left, 0px))',
    ],
    'bottom nav safe areas preserve 5px/8px padding',
  );

  const fab = ruleBlocks(/\.fab\s*\{[^}]*\}/g);
  expectRule(
    fab,
    [
      'right: max(18px, env(safe-area-inset-right, 0px))',
      'bottom: calc(76px + max(0px, env(safe-area-inset-bottom, 0px)))',
    ],
    'floating Add button safe areas preserve 18px/76px offsets',
  );

  const sheet = ruleBlocks(/\.sheet,\s*\.sheet-wide\s*\{[^}]*\}/g);
  expectRule(
    sheet,
    [
      'padding: 18px max(16px, env(safe-area-inset-right, 0px)) calc(20px + max(0px, env(safe-area-inset-bottom, 0px))) max(16px, env(safe-area-inset-left, 0px))',
    ],
    'bottom sheet safe areas preserve 18px/16px/20px padding',
  );

  const notifPanel = ruleBlocks(/\.notif-panel\s*\{[^}]*\}/g);
  expectRule(
    notifPanel,
    [
      'top: calc(var(--mobile-topbar-height) + max(0px, env(safe-area-inset-top, 0px)))',
      'right: max(10px, env(safe-area-inset-right, 0px))',
      'left: max(10px, env(safe-area-inset-left, 0px))',
    ],
    'notifications panel clears the two-row mobile topbar and keeps safe side offsets',
  );

  const commandBackdrop = ruleBlocks(/\.command-backdrop\s*\{[^}]*\}/g);
  expectRule(
    commandBackdrop,
    [
      'padding: calc(8px + max(0px, env(safe-area-inset-top, 0px))) max(10px, env(safe-area-inset-right, 0px)) calc(8px + max(0px, env(safe-area-inset-bottom, 0px))) max(10px, env(safe-area-inset-left, 0px))',
    ],
    'search palette backdrop safe areas preserve 8px/10px padding',
  );

  const offlineBanner = ruleBlocks(/\.offline-banner\s*\{[^}]*\}/g);
  expectRule(
    offlineBanner,
    [
      'padding: calc(8px + max(0px, env(safe-area-inset-top, 0px))) max(16px, env(safe-area-inset-right, 0px)) 8px max(16px, env(safe-area-inset-left, 0px))',
    ],
    'offline banner safe areas preserve 8px/16px padding',
  );
});

test('offline banner owns the top safe inset while sticky chrome stays below notices', () => {
  const normalized = normalize(css);
  assert.ok(
    normalized.includes(
      '.offline-banner + .layout, .app-notices:has(> .offline-banner) + .layout { --safe-top: 0px; }',
    ),
    'layout override should match direct offline banner and .app-notices wrapper',
  );
  assert.ok(
    !normalized.includes('.offline-banner + .layout .topbar'),
    'offline banner must not override topbar positioning for direct sibling layouts',
  );
  assert.ok(
    !normalized.includes('.app-notices:has(> .offline-banner) + .layout .topbar'),
    'offline banner must not override topbar positioning inside .app-notices layouts',
  );

  const topbar = ruleBlocks(/\.topbar\s*\{[^}]*\}/g);
  expectRule(
    topbar,
    [
      'position: sticky',
      'top: var(--app-notices-height, 0px)',
      'height: calc(var(--header-height) + var(--safe-top))',
    ],
    'topbar stays sticky below the notice stack and uses the shared safe-top value',
  );

  const sidebar = ruleBlocks(/\.sidebar\s*\{[^}]*\}/g);
  expectRule(
    sidebar,
    [
      'top: var(--app-notices-height, 0px)',
      'padding: max(18px, var(--safe-top))',
    ],
    'sidebar top padding should honor the shared offline-banner safe-top override',
  );
});

test('standalone mode disables chrome selection and overscroll but keeps content selectable', () => {
  const standalone = css.match(/@media\s*\(display-mode:\s*standalone\)\s*\{[\s\S]*\}\s*$/);
  assert.ok(standalone, 'missing display-mode: standalone rules');
  const block = standalone[0];
  assert.match(block, /overscroll-behavior-y:\s*contain/);
  assert.match(block, /\.sidebar,\s*\.topbar,\s*\.mnav,\s*\.fab,\s*button\s*\{[^}]*user-select:\s*none/s);
  assert.match(block, /\.main\s*\{[^}]*user-select:\s*text/s);
  assert.match(block, /\.main\s*\{[^}]*-webkit-user-select:\s*text/s);
  assert.match(block, /input,\s*select,\s*textarea\s*\{[^}]*user-select:\s*text/s);
  assert.match(block, /input,\s*select,\s*textarea\s*\{[^}]*-webkit-user-select:\s*text/s);
});
