import test from 'node:test';
import assert from 'node:assert/strict';
import { readFileSync } from 'node:fs';
import { dirname, resolve } from 'node:path';
import { fileURLToPath } from 'node:url';

const webRoot = resolve(dirname(fileURLToPath(import.meta.url)), '..');
const schema = JSON.parse(readFileSync(resolve(webRoot, 'openapi.json'), 'utf8'));
const generatedTypes = readFileSync(resolve(webRoot, 'src', 'generated', 'api.ts'), 'utf8');
const apiSource = readFileSync(resolve(webRoot, 'src', 'api.ts'), 'utf8');

function interfaceBody(name) {
  const match = generatedTypes.match(new RegExp(`export interface ${name} \\{([\\s\\S]*?)\\n\\}`));
  assert.ok(match, `generated interface ${name} should exist`);
  return match[1];
}

function assertHasFields(name, fields) {
  const body = interfaceBody(name);
  for (const field of fields) {
    assert.match(body, new RegExp(`\\b${field}\\??:`), `${name} should include ${field}`);
  }
}

test('committed OpenAPI snapshot covers core API paths and schemas', () => {
  assert.match(schema.openapi, /^3\.1\./);
  for (const path of [
    '/api/v1/auth/me',
    '/api/v1/assets',
    '/api/v1/assets/{asset_id}',
    '/api/v1/assets/xirr',
    '/api/v1/assets/{asset_id}/documents',
    '/api/v1/loans',
    '/api/v1/loans/{loan_id}/payments',
    '/api/v1/insurance-policies',
    '/api/v1/networth',
    '/api/v1/documents/config',
    '/api/v1/oauth/consent',
  ]) {
    assert.ok(schema.paths[path], `OpenAPI snapshot should include ${path}`);
  }
  for (const name of [
    'AssetOut',
    'DepositSummaryOut',
    'LoanOut',
    'PolicyOut',
    'NetWorthOut',
    'AuthOut',
    'UserOut',
    'BusinessSummaryOut',
    'InvestmentSummaryOut',
    'InvestmentMemberLedgersOut',
    'DocumentOut',
    'CsvImportResult',
  ]) {
    assert.ok(schema.components.schemas[name], `OpenAPI snapshot should include schema ${name}`);
  }
});

test('generated TypeScript contracts cover core API shapes', () => {
  assert.match(generatedTypes, /AUTO-GENERATED FILE - DO NOT EDIT/);
  assert.doesNotMatch(generatedTypes, /@ts-nocheck/);
  assertHasFields('AssetOut', [
    'id',
    'category',
    'name',
    'owner_allocations',
    'invested_paise',
    'current_value_paise',
    'status',
    'details',
    'deposit_summary',
    'xirr_pct',
    'valuation_stale',
    'current_value_available',
    'valuation_message',
  ]);
  assertHasFields('LoanOut', [
    'id',
    'type',
    'name',
    'outstanding_principal_paise',
    'remaining_total_paise',
    'has_legacy_prepayment',
    'collateral',
  ]);
  assertHasFields('PolicyOut', [
    'id',
    'category',
    'name',
    'premium_paise',
    'frequency',
    'next_due_on',
    'status',
  ]);
  assertHasFields('NetWorthOut', [
    'assets_paise',
    'liabilities_paise',
    'net_worth_paise',
    'asset_lines',
    'portfolio_xirr_pct',
  ]);
  assertHasFields('AuthOut', ['user', 'csrf_token']);
  assertHasFields('BusinessSummaryOut', [
    'transactions',
    'by_owner',
    'monthly',
    'capital_balance_paise',
  ]);
  assertHasFields('InvestmentMemberLedgersOut', [
    'household',
    'members',
    'reconciliation',
    'ownership_state',
  ]);
  assertHasFields('DocumentOut', ['original_name', 'content_type', 'size_bytes', 'url']);
});

test('api.ts consumes generated contracts instead of duplicating core types', () => {
  assert.match(apiSource, /import type \* as OpenApi from '\.\/generated\/api';/);
  for (const name of [
    'User',
    'Session',
    'Owner',
    'Asset',
    'AssetCreateInput',
    'Loan',
    'LoanCreateInput',
    'Policy',
    'NetWorth',
    'Snapshot',
    'Activity',
    'BusinessSummary',
    'InvestmentSummary',
    'ReminderNotification',
    'MetalRates',
    'CsvImportResult',
  ]) {
    assert.match(apiSource, new RegExp(`export type ${name} =`), `${name} should be a generated alias`);
    assert.doesNotMatch(
      apiSource,
      new RegExp(`export interface ${name} \\{`),
      `${name} should not be hand-maintained`,
    );
  }
  assert.match(apiSource, /export interface OAuthToken \{/);
  assert.match(apiSource, /export interface OAuthConsentDetails \{/);
});
