import test from 'node:test';
import assert from 'node:assert/strict';
import {
  DEFAULT_FULL_BACKUP_LIMITS,
  FULL_RESTORE_CONFIRMATION,
  formatFullBackupLimit,
  fullBackupLimitsSummary,
  orphanUploadWarning,
  parseFullBackupDownloadError,
  validateFullRestoreForm,
} from '../src/fullBackup.ts';

test('full backup size formatting mirrors configured limits', () => {
  assert.equal(FULL_RESTORE_CONFIRMATION, 'REPLACE');
  assert.equal(formatFullBackupLimit(512), '512 B');
  assert.equal(formatFullBackupLimit(1024), '1 KB');
  assert.equal(formatFullBackupLimit(1536), '1.5 KB');
  assert.equal(formatFullBackupLimit(10 * 1024 * 1024), '10 MB');
  assert.equal(formatFullBackupLimit(512 * 1024 * 1024), '512 MB');
  assert.equal(formatFullBackupLimit(1024 * 1024 * 1024), '1 GB');
  assert.equal(formatFullBackupLimit(1.5 * 1024 * 1024 * 1024), '1.5 GB');
  assert.equal(formatFullBackupLimit(-5), '0 B');
  assert.equal(formatFullBackupLimit(Number.NaN), '0 B');
});

test('full backup limits summary includes every configured hard limit', () => {
  const summary = fullBackupLimitsSummary({
    full_backup_max_bytes: 20 * 1024 * 1024,
    full_backup_max_uncompressed_bytes: 40 * 1024 * 1024,
    full_backup_max_files: 1234,
    full_backup_max_compression_ratio: 25.5,
  });
  assert.match(summary, /archive up to 20 MB/);
  assert.match(summary, /40 MB total uncompressed/);
  assert.match(summary, /1,234 files/);
  assert.match(summary, /25\.5:1 maximum compression ratio/);
  assert.match(summary, /rejected before any changes/);
  assert.match(
    fullBackupLimitsSummary(DEFAULT_FULL_BACKUP_LIMITS),
    /archive up to 512 MB, 1 GB total uncompressed, 10,000 files and a 100:1/,
  );
});

test('orphan upload warnings surface omitted unreferenced files without names', () => {
  assert.equal(orphanUploadWarning(0), null);
  assert.equal(orphanUploadWarning(-1), null);
  assert.equal(orphanUploadWarning(Number.NaN), null);
  assert.equal(
    orphanUploadWarning(1),
    '1 unreferenced upload file found in storage is omitted from full backups. Run cleanup-uploads to remove it.',
  );
  assert.equal(
    orphanUploadWarning(3),
    '3 unreferenced upload files found in storage are omitted from full backups. Run cleanup-uploads to remove them.',
  );
});

test('restore validation requires a .zip file and exact REPLACE confirmation', () => {
  assert.deepEqual(
    validateFullRestoreForm({
      fileName: null,
      fileSize: null,
      confirmation: 'REPLACE',
      password: 'secret',
    }),
    { field: 'file', message: 'Choose a full backup .zip file to restore.' },
  );
  assert.doesNotMatch(
    validateFullRestoreForm({
      fileName: 'backup.tar.gz',
      fileSize: 10,
      confirmation: 'REPLACE',
      password: 'secret',
    })?.message ?? '',
    /^$/,
  );
  assert.equal(
    validateFullRestoreForm({
      fileName: 'backup.zip',
      fileSize: 0,
      confirmation: 'REPLACE',
      password: 'secret',
    })?.field,
    'file',
  );
  assert.equal(
    validateFullRestoreForm({
      fileName: 'backup.zip',
      fileSize: 2048,
      confirmation: 'REPLACE',
      password: 'secret',
      maxBytes: 1024,
    })?.message,
    'That file is larger than the 1 KB full backup limit.',
  );
  for (const confirmation of ['', 'replace', 'Replace', 'REPLACE ', 'YES']) {
    assert.equal(
      validateFullRestoreForm({
        fileName: 'backup.zip',
        fileSize: 100,
        confirmation,
        password: 'secret',
      })?.field,
      'confirmation',
      JSON.stringify(confirmation),
    );
  }
  assert.equal(
    validateFullRestoreForm({
      fileName: 'backup.zip',
      fileSize: 100,
      confirmation: 'REPLACE',
      password: '',
    })?.field,
    'password',
  );
  assert.equal(
    validateFullRestoreForm({
      fileName: 'BACKUP.ZIP',
      fileSize: 100,
      confirmation: 'REPLACE',
      password: 'secret',
      maxBytes: 1024,
    }),
    null,
  );
});

test('post-preflight download errors extract clear messages from iframe bodies', () => {
  assert.equal(parseFullBackupDownloadError(''), null);
  assert.equal(parseFullBackupDownloadError('   \n '), null);
  assert.equal(
    parseFullBackupDownloadError('{"detail":"Full backup archive exceeds the configured limit"}'),
    'Full backup archive exceeds the configured limit',
  );
  assert.equal(
    parseFullBackupDownloadError(
      JSON.stringify({ detail: [{ msg: 'Not authenticated' }, { msg: 'Retry later' }] }),
    ),
    'Not authenticated. Retry later',
  );
  assert.equal(
    parseFullBackupDownloadError(
      JSON.stringify({
        error: {
          code: 'payload_too_large',
          message: 'Request body too large',
          details: null,
          request_id: 'req_123',
        },
        detail: 'Request body too large',
      }),
    ),
    'Request body too large',
  );
  assert.equal(
    parseFullBackupDownloadError('plain failure text'),
    'Could not download the full backup: plain failure text',
  );
  assert.match(
    parseFullBackupDownloadError('<html><body><h1>Service unavailable</h1></body></html>') ?? '',
    /^Could not download the full backup: Service unavailable$/,
  );
});
