import { readFileSync } from 'node:fs';
import test from 'node:test';
import assert from 'node:assert/strict';

const html = readFileSync(new URL('../index.html', import.meta.url), 'utf8');
const css = readFileSync(new URL('../src/theme.css', import.meta.url), 'utf8');
const manifest = JSON.parse(
  readFileSync(new URL('../public/manifest.webmanifest', import.meta.url), 'utf8'),
);

function rules(pattern) {
  return [...css.matchAll(pattern)].map((match) => match[0]);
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

test('mobile shell safe areas use env() with non-zero fallbacks', () => {
  const topbar = rules(/\.topbar\s*\{[^}]*\}/g);
  assert.ok(
    topbar.some(
      (rule) =>
        rule.includes('env(safe-area-inset-top') &&
        (rule.includes('max(') || rule.includes('calc(')),
    ),
    'topbar should pad the top safe area with max()/calc()',
  );

  const sidebar = rules(/\.sidebar\s*\{[^}]*\}/g);
  assert.ok(
    sidebar.some(
      (rule) =>
        rule.includes('env(safe-area-inset-top') &&
        rule.includes('env(safe-area-inset-bottom') &&
        rule.includes('env(safe-area-inset-left') &&
        rule.includes('env(safe-area-inset-right'),
    ),
    'sidebar should respect all safe-area insets',
  );

  const mnav = rules(/\.mnav\s*\{[^}]*\}/g);
  assert.ok(
    mnav.some(
      (rule) =>
        rule.includes('env(safe-area-inset-bottom') &&
        rule.includes('env(safe-area-inset-left') &&
        rule.includes('env(safe-area-inset-right') &&
        (rule.includes('max(') || rule.includes('calc(')),
    ),
    'bottom nav should pad above the home indicator and side insets',
  );

  const fab = rules(/\.fab\s*\{[^}]*\}/g);
  assert.ok(
    fab.some(
      (rule) =>
        rule.includes('env(safe-area-inset-bottom') &&
        rule.includes('env(safe-area-inset-right') &&
        rule.includes('calc('),
    ),
    'floating Add button should clear the bottom and right insets',
  );

  const sheet = rules(/\.sheet,\s*\.sheet-wide\s*\{[^}]*\}/g);
  assert.ok(
    sheet.some(
      (rule) =>
        rule.includes('env(safe-area-inset-bottom') &&
        rule.includes('env(safe-area-inset-left') &&
        rule.includes('env(safe-area-inset-right') &&
        rule.includes('calc('),
    ),
    'bottom sheet should pad its bottom and side safe areas',
  );
});

test('standalone mode disables chrome selection and overscroll but keeps content selectable', () => {
  const standalone = css.match(/@media\s*\(display-mode:\s*standalone\)\s*\{[\s\S]*\}\s*$/);
  assert.ok(standalone, 'missing display-mode: standalone rules');
  const block = standalone[0];
  assert.match(block, /overscroll-behavior-y:\s*contain/);
  assert.match(block, /\.sidebar,\s*\.topbar,\s*\.mnav,\s*\.fab,\s*button/);
  assert.match(block, /-webkit-user-select:\s*none/);
  assert.match(block, /user-select:\s*none/);
  assert.match(block, /\.main\s*\{[^}]*user-select:\s*text/s);
});
