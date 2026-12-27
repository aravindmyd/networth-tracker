import test from 'node:test';
import assert from 'node:assert/strict';
import { spawnSync } from 'node:child_process';
import { copyFileSync, mkdtempSync, readFileSync, rmSync, writeFileSync } from 'node:fs';
import { tmpdir } from 'node:os';
import { dirname, join, resolve } from 'node:path';
import { fileURLToPath } from 'node:url';

const webRoot = resolve(dirname(fileURLToPath(import.meta.url)), '..');
const schema = JSON.parse(readFileSync(resolve(webRoot, 'openapi.json'), 'utf8'));
const generatedTypes = readFileSync(resolve(webRoot, 'src', 'generated', 'api.ts'), 'utf8');
const apiSource = readFileSync(resolve(webRoot, 'src', 'api.ts'), 'utf8');
const schemaPath = resolve(webRoot, 'openapi.json');
const generatedPath = resolve(webRoot, 'src', 'generated', 'api.ts');
const generatorScript = resolve(webRoot, 'scripts', 'generate-api.mjs');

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
    '/api/v1/assets/{asset_id}/units-nav',
    '/api/v1/loans',
    '/api/v1/loans/{loan_id}/payments',
    '/api/v1/insurance-policies',
    '/api/v1/networth',
    '/api/v1/documents/config',
    '/api/v1/backup/full',
    '/api/v1/backup/full/config',
    '/api/v1/backup/full/status',
    '/api/v1/restore/full',
    '/api/v1/oauth/consent',
  ]) {
    assert.ok(schema.paths[path], `OpenAPI snapshot should include ${path}`);
  }
  for (const name of [
    'AssetOut',
    'UnitsNavUpdate',
    'UnitsNavSnapshotOut',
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
    'FullBackupConfigOut',
    'FullBackupStatusOut',
    'CsvImportResult',
    'ErrorInfoOut',
    'ErrorEnvelopeOut',
    'ValidationIssueOut',
  ]) {
    assert.ok(schema.components.schemas[name], `OpenAPI snapshot should include schema ${name}`);
  }
});

test('generated TypeScript contracts cover core API shapes', () => {
  assert.match(generatedTypes, /AUTO-GENERATED FILE - DO NOT EDIT/);
  assert.doesNotMatch(generatedTypes, /@ts-nocheck/);
  assert.doesNotMatch(generatedTypes, /eslint-disable/);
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
  assertHasFields('FullBackupConfigOut', [
    'full_backup_max_bytes',
    'full_backup_max_uncompressed_bytes',
    'full_backup_max_files',
    'full_backup_max_compression_ratio',
    'orphan_upload_files',
  ]);
  assertHasFields('FullBackupStatusOut', ['ready', 'issues', 'orphan_upload_files']);
  assertHasFields('ErrorEnvelopeOut', ['error', 'detail']);
  assertHasFields('ErrorInfoOut', ['code', 'message', 'details', 'request_id']);
  assertHasFields('ValidationIssueOut', ['type', 'loc', 'msg']);
  assert.doesNotMatch(
    interfaceBody('ErrorInfoOut'),
    /\bdetails\??:\s*any\s*;/,
    'ErrorInfoOut.details must be typed (validation issue list or object/null), not bare any',
  );
  const networthDefault =
    schema.paths['/api/v1/networth'].get.responses.default?.content?.['application/json']
      ?.schema?.$ref;
  assert.equal(networthDefault, '#/components/schemas/ErrorEnvelopeOut');
  const tokensDefault =
    schema.paths['/api/v1/oauth/tokens'].get.responses.default?.content?.[
      'application/json'
    ]?.schema?.$ref;
  assert.equal(tokensDefault, '#/components/schemas/ErrorEnvelopeOut');
  const oauthDefault =
    schema.paths['/oauth/register'].post.responses.default?.content?.[
      'application/json'
    ]?.schema?.$ref;
  assert.notEqual(oauthDefault, '#/components/schemas/ErrorEnvelopeOut');
  const restoreOperation = schema.paths['/api/v1/restore/full'].post;
  assert.ok(restoreOperation.requestBody, 'restore/full should document its request body');
  const multipart = restoreOperation.requestBody.content['multipart/form-data'];
  assert.ok(multipart?.schema, 'restore/full should document multipart/form-data');
  assert.deepEqual(multipart.schema.required, ['file', 'confirmation', 'password']);
  assert.equal(multipart.schema.properties.file.format, 'binary');
  for (const code of ['400', '401', '403', '413', '415', '422', '429']) {
    assert.ok(restoreOperation.responses[code], `restore/full should document ${code}`);
  }
});

test('api.ts consumes generated contracts instead of duplicating core types', () => {
  assert.match(apiSource, /import type \* as OpenApi from '\.\/generated\/api';/);
  for (const name of [
    'User',
    'Session',
    'Owner',
    'Asset',
    'AssetCreateInput',
    'AssetUpdateInput',
    'Loan',
    'LoanCreateInput',
    'LoanUpdateInput',
    'Policy',
    'PolicyCreateInput',
    'PolicyUpdateInput',
    'NetWorth',
    'Snapshot',
    'Activity',
    'BusinessSummary',
    'InvestmentSummary',
    'ReminderNotification',
    'MetalRates',
    'CsvImportResult',
    'FullBackupConfig',
    'FullBackupStatus',
  ]) {
    assert.match(apiSource, new RegExp(`export type ${name} =`), `${name} should be a generated alias`);
    assert.doesNotMatch(
      apiSource,
      new RegExp(`export interface ${name} \\{`),
      `${name} should not be hand-maintained`,
    );
  }
  assert.match(apiSource, /export type ApiErrorEnvelope = OpenApi\.ErrorEnvelopeOut;/);
  assert.match(apiSource, /export type ApiValidationIssue = OpenApi\.ValidationIssueOut;/);
  assert.match(apiSource, /export interface OAuthToken \{/);
  assert.match(apiSource, /export interface OAuthConsentDetails \{/);
  for (const method of [
    'fullBackupConfig:',
    'fullBackupStatus:',
    'fullBackupDownloadUrl:',
    'restoreFullBackup:',
    'getUnitsNavHistory:',
    'updateUnitsNav:',
  ]) {
    assert.ok(apiSource.includes(method), `api.ts should expose ${method}`);
  }
});


function runCheckTypes(schema, output) {
  return spawnSync(
    process.execPath,
    [generatorScript, '--check-types', '--schema', schema, '--output', output],
    { encoding: 'utf8' },
  );
}

test('check:api:types fails when generated TypeScript drifts from the snapshot', () => {
  const tempDir = mkdtempSync(join(tmpdir(), 'wt-api-check-types-'));
  try {
    const tempSchema = join(tempDir, 'openapi.json');
    const tempGenerated = join(tempDir, 'api.ts');
    copyFileSync(schemaPath, tempSchema);
    copyFileSync(generatedPath, tempGenerated);

    const clean = runCheckTypes(tempSchema, tempGenerated);
    assert.equal(clean.status, 0, clean.stderr);

    writeFileSync(tempGenerated, `${readFileSync(tempGenerated, 'utf8')}\n// drift\n`, 'utf8');
    const drifted = runCheckTypes(tempSchema, tempGenerated);
    assert.notEqual(drifted.status, 0, 'stale generated TypeScript must fail the check');
    assert.match(drifted.stderr, /Generated API types are stale/);
  } finally {
    rmSync(tempDir, { recursive: true, force: true });
  }
});

test('check:api:types fails when the snapshot schema changes without regenerating', () => {
  const tempDir = mkdtempSync(join(tmpdir(), 'wt-api-schema-drift-'));
  try {
    const tempSchema = join(tempDir, 'openapi.json');
    const tempGenerated = join(tempDir, 'api.ts');
    copyFileSync(schemaPath, tempSchema);
    copyFileSync(generatedPath, tempGenerated);

    const mutated = JSON.parse(readFileSync(tempSchema, 'utf8'));
    mutated.components.schemas.AssetOut.properties.drift_probe = {
      title: 'Drift Probe',
      type: 'string',
    };
    writeFileSync(tempSchema, `${JSON.stringify(mutated, null, 2)}\n`, 'utf8');
    const result = runCheckTypes(tempSchema, tempGenerated);
    assert.notEqual(result.status, 0, 'changed schema must fail the generated-TypeScript check');
    assert.match(result.stderr, /Generated API types are stale/);
  } finally {
    rmSync(tempDir, { recursive: true, force: true });
  }
});
