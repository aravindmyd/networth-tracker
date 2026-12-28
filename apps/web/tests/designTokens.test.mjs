import { readFileSync } from 'node:fs';
import test from 'node:test';
import assert from 'node:assert/strict';

const css = readFileSync(new URL('../src/theme.css', import.meta.url), 'utf8');

function token(name) {
  const match = css.match(new RegExp(`--${name}:\\s*(#[0-9a-fA-F]{6})`));
  assert.ok(match, `missing color token --${name}`);
  return match[1];
}

function sizeToken(name) {
  const match = css.match(new RegExp(`--${name}:\\s*([0-9.]+)px`));
  assert.ok(match, `missing size token --${name}`);
  return Number(match[1]);
}

function luminance(hex) {
  const channels = [1, 3, 5].map((start) => parseInt(hex.slice(start, start + 2), 16) / 255);
  const linear = channels.map((value) =>
    value <= 0.03928 ? value / 12.92 : ((value + 0.055) / 1.055) ** 2.4,
  );
  return 0.2126 * linear[0] + 0.7152 * linear[1] + 0.0722 * linear[2];
}

function contrast(foreground, background) {
  const first = luminance(foreground);
  const second = luminance(background);
  return (Math.max(first, second) + 0.05) / (Math.min(first, second) + 0.05);
}

test('form control borders meet WCAG 1.4.11 non-text contrast', () => {
  const control = token('border-control');
  const hover = token('border-control-hover');
  const surfaces = [token('bg'), token('surface-soft')];
  for (const surface of surfaces) {
    assert.ok(
      contrast(control, surface) >= 3,
      `--border-control ${control} on ${surface} is ${contrast(control, surface).toFixed(2)}:1`,
    );
    assert.ok(
      contrast(hover, surface) >= 3,
      `--border-control-hover ${hover} on ${surface} is ${contrast(hover, surface).toFixed(2)}:1`,
    );
  }
  assert.match(css, /\.input\s*\{[^}]*border:\s*1px solid var\(--border-control\)/s);
  assert.match(css, /\.input:hover\s*\{[^}]*border-color:\s*var\(--border-control-hover\)/s);
});

test('text tokens and muted helper text meet WCAG AA contrast', () => {
  const surfaces = [token('bg'), token('surface-soft')];
  for (const surface of surfaces) {
    assert.ok(contrast(token('text'), surface) >= 4.5);
    assert.ok(contrast(token('muted'), surface) >= 4.5);
    assert.ok(contrast(token('primary'), surface) >= 4.5);
  }
});

test('typography scale keeps body, inputs and smallest meta readable', () => {
  assert.ok(sizeToken('text-body') >= 15);
  assert.ok(sizeToken('text-label') >= 13);
  assert.ok(sizeToken('text-input') >= 14);
  assert.ok(sizeToken('text-sm') >= 13);
  assert.ok(sizeToken('text-xs') >= 12);

  const sizes = [...css.matchAll(/font-size:\s*([0-9]+(?:\.[0-9]+)?)px/g)].map((match) =>
    Number(match[1]),
  );
  assert.ok(sizes.length > 0);
  assert.ok(
    sizes.every((size) => size >= 12),
    `theme.css contains font-size below 12px: ${sizes.filter((size) => size < 12).join(', ')}`,
  );
  assert.match(css, /body\s*\{[^}]*font-size:\s*var\(--text-body\)/s);
  assert.match(css, /\.hint\s*\{[^}]*font-size:\s*var\(--text-xs\)/s);
});

const layoutTokens = [
  'page-inset',
  'space-1',
  'space-2',
  'space-3',
  'space-4',
  'space-5',
  'space-6',
  'space-7',
  'card-pad-x',
  'card-pad-y',
  'cell-pad-x',
  'cell-pad-y',
  'grid-gap',
  'radius',
  'radius-sm',
];

test('layout tokens are defined in :root', () => {
  const root = css.match(/^:root\s*\{([^}]*)\}/m);
  assert.ok(root, 'theme.css must define a :root block');
  for (const name of layoutTokens) {
    assert.match(root[1], new RegExp(`--${name}:\\s*[0-9.]+px`), `missing layout token --${name}`);
  }
});

test('layout tokens are referenced outside their definitions', () => {
  const usage = css.split('\n').filter((line) => !/^\s*--[\w-]+:/.test(line)).join('\n');
  for (const name of layoutTokens) {
    assert.ok(usage.includes(`var(--${name})`), `layout token --${name} is defined but never used`);
  }
});

test('the most-used layout tokens are referenced more than once', () => {
  const usage = css.split('\n').filter((line) => !/^\s*--[\w-]+:/.test(line)).join('\n');
  for (const name of ['space-5', 'card-pad-x']) {
    const count = usage.split(`var(--${name})`).length - 1;
    assert.ok(count >= 2, `--${name} is referenced ${count} time(s), expected at least 2`);
  }
});

test('page, pagehead, detail and settings containers do not shift the h1 with their own inset', () => {
  for (const selector of ['page', 'pagehead', 'detail-page', 'settings-page']) {
    const rules = [...css.matchAll(new RegExp(`^\\s*\\.${selector}\\s*\\{([^}]*)\\}`, 'gm'))];
    assert.ok(rules.length > 0, `missing .${selector} rule`);
    for (const [, body] of rules) {
      assert.doesNotMatch(
        body,
        /(^|[\s;])(padding-left|padding-inline|padding-inline-start|margin-left|margin-inline|margin-inline-start)\s*:/,
        `.${selector} sets a left inset`,
      );
      if (selector !== 'page') {
        assert.doesNotMatch(body, /(^|[\s;])(padding|margin)\s*:/, `.${selector} sets its own padding or margin`);
        assert.doesNotMatch(body, /max-width/, `.${selector} caps its own width`);
      }
    }
  }
});

test('legacy styles.css stays shrunk and does not grow new rules', () => {
  const legacyPath = new URL('../src/styles.css', import.meta.url);
  const legacyCss = readFileSync(legacyPath, 'utf8');
  const lines = legacyCss.split('\n').length;
  assert.ok(
    lines <= 1850,
    `legacy styles.css grew to ${lines} lines (budget: 1850); add new styles in theme.css instead`,
  );
});
