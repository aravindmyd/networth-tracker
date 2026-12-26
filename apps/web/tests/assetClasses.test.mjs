import test from 'node:test';
import assert from 'node:assert/strict';
import { readFileSync } from 'node:fs';
import {
  ASSET_CATEGORIES,
  ASSET_CLASSES,
  ASSET_GROUPS,
  assetClass,
  assetClassLabel,
  assetGroup,
  assetGroupForClass,
  assetGroupLabelForClass,
  categoryLabel,
  defaultAssetClass,
  defaultCategoryForGroup,
  isAssetClass,
  isAssetGroup,
  statusLabel,
} from '../src/labels.ts';

test('asset class catalogue renames gold class and adds separate jewellery class', () => {
  const labels = Object.fromEntries(ASSET_CLASSES.map((item) => [item.value, item.label]));
  assert.equal(labels.gold, 'Silver / Gold Coins');
  assert.equal(labels.jewellery, 'Jewellery');
  assert.equal(assetClassLabel('gold'), 'Silver / Gold Coins');
  assert.equal(assetClassLabel('jewellery'), 'Jewellery');
  assert.equal(new Set(ASSET_CLASSES.map((item) => item.value)).size, ASSET_CLASSES.length);
});

test('defaultAssetClass maps every category and separates jewellery from coins', () => {
  const expected = {
    business: 'business',
    real_estate: 'real_estate',
    stocks: 'equity',
    mutual_funds: 'equity',
    nps: 'debt',
    epf: 'debt',
    fd: 'debt',
    rd: 'debt',
    gold: 'gold',
    silver: 'gold',
    jewellery: 'jewellery',
    bank: 'cash',
    cash: 'cash',
    other: 'other',
    unknown_category: 'other',
  };
  for (const [category, expectedClass] of Object.entries(expected)) {
    assert.equal(defaultAssetClass(category), expectedClass, category);
  }
});

test('assetClass honours valid overrides and ignores invalid values', () => {
  assert.equal(assetClass({ category: 'jewellery' }), 'jewellery');
  assert.equal(assetClass({ category: 'jewellery', details: { asset_class: 'gold' } }), 'gold');
  assert.equal(assetClass({ category: 'gold', details: { asset_class: 'jewellery' } }), 'jewellery');
  assert.equal(assetClass({ category: 'jewellery', details: { asset_class: 'bogus' } }), 'jewellery');
});

test('asset class groups map coins and jewellery to distinct Assets filters', () => {
  const classGroups = {
    business: 'business',
    equity: 'equity',
    real_estate: 'real_estate',
    debt: 'debt',
    gold: 'coins',
    jewellery: 'jewellery',
    cash: 'other',
    other: 'other',
  };
  for (const [value, expectedGroup] of Object.entries(classGroups)) {
    assert.equal(assetGroupForClass(value), expectedGroup, value);
  }
  const categoryGroups = {
    gold: 'coins',
    silver: 'coins',
    jewellery: 'jewellery',
    cash: 'other',
    bank: 'other',
    other: 'other',
    business: 'business',
    real_estate: 'real_estate',
    stocks: 'equity',
    mutual_funds: 'equity',
    nps: 'debt',
    epf: 'debt',
    fd: 'debt',
    rd: 'debt',
  };
  for (const [category, expectedGroup] of Object.entries(categoryGroups)) {
    assert.equal(assetGroup(category), expectedGroup, category);
  }
});

test('Assets filter groups expose Silver / Gold Coins and Jewellery pills', () => {
  const labels = Object.fromEntries(ASSET_GROUPS.map((item) => [item.value, item.label]));
  assert.equal(labels.coins, 'Silver / Gold Coins');
  assert.equal(labels.jewellery, 'Jewellery');
  assert.equal(labels.other, 'Other');
  assert.equal(isAssetGroup('coins'), true);
  assert.equal(isAssetGroup('jewellery'), true);
  assert.equal(isAssetGroup('bogus'), false);
});

test('drill-down labels match class mapping', () => {
  assert.equal(assetGroupLabelForClass('gold'), 'Silver / Gold Coins');
  assert.equal(assetGroupLabelForClass('jewellery'), 'Jewellery');
  assert.equal(assetGroupLabelForClass('cash'), 'Other');
  assert.equal(assetGroupLabelForClass('other'), 'Other');
});

test('Add asset from each filter group prefills a matching category', () => {
  const expected = {
    all: 'real_estate',
    real_estate: 'real_estate',
    business: 'business',
    equity: 'stocks',
    debt: 'fd',
    coins: 'gold',
    jewellery: 'jewellery',
    other: 'other',
  };
  for (const [group, category] of Object.entries(expected)) {
    assert.equal(defaultCategoryForGroup(group), category, group);
    if (group !== 'all') {
      assert.equal(assetGroup(category), group, `${group} -> ${category} belongs to the group`);
    }
  }
});


test('prototype-key overrides are ignored and labels use own keys only', () => {
  for (const key of ['constructor', 'toString', '__proto__', 'hasOwnProperty']) {
    assert.equal(isAssetClass(key), false, key);
    assert.equal(assetClass({ category: 'jewellery', details: { asset_class: key } }), 'jewellery', key);
    assert.equal(assetClass({ category: 'gold', details: { asset_class: key } }), 'gold', key);
  }
  assert.equal(assetClassLabel('constructor'), 'Constructor');
  assert.equal(categoryLabel('toString'), 'ToString');
  assert.equal(statusLabel('constructor'), 'Constructor');
  // Search text must also fall back to the default class/category labels.
  assert.equal(assetClassLabel('gold'), 'Silver / Gold Coins');
});

test('asset taxonomy matches the shared Python/TypeScript fixture', () => {
  const fixture = JSON.parse(
    readFileSync(new URL('../../../tests/fixtures/asset_taxonomy.json', import.meta.url), 'utf8'),
  );
  assert.deepEqual(ASSET_CLASSES, fixture.asset_classes);
  assert.deepEqual(ASSET_GROUPS, fixture.asset_groups);
  assert.deepEqual(ASSET_CATEGORIES, fixture.asset_categories);
  for (const [status, label] of Object.entries(fixture.status_labels)) {
    assert.equal(statusLabel(status), label, status);
  }
  for (const item of fixture.asset_classes) {
    assert.equal(assetClassLabel(item.value), item.label, item.value);
  }
  for (const [category, expected] of Object.entries(fixture.default_class_by_category)) {
    assert.equal(defaultAssetClass(category), expected, category);
  }
  for (const [value, expected] of Object.entries(fixture.class_groups)) {
    assert.equal(assetGroupForClass(value), expected, value);
  }
  for (const [category, expected] of Object.entries(fixture.category_groups)) {
    assert.equal(assetGroup(category), expected, category);
  }
});
