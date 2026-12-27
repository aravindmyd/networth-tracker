// Pure helpers for the Settings full backup (ZIP with images/documents) UI.

export const FULL_RESTORE_CONFIRMATION = 'REPLACE';

export interface FullBackupLimits {
  full_backup_max_bytes: number;
  full_backup_max_uncompressed_bytes: number;
  full_backup_max_files: number;
  full_backup_max_compression_ratio: number;
}

export const DEFAULT_FULL_BACKUP_LIMITS: FullBackupLimits = {
  full_backup_max_bytes: 512 * 1024 * 1024,
  full_backup_max_uncompressed_bytes: 1024 * 1024 * 1024,
  full_backup_max_files: 10_000,
  full_backup_max_compression_ratio: 100,
};

export function formatFullBackupLimit(bytes: number): string {
  const safe = Number.isFinite(bytes) && bytes > 0 ? bytes : 0;
  if (safe >= 1024 * 1024 * 1024) {
    const value = safe / (1024 * 1024 * 1024);
    return `${Number.isInteger(value) ? value : value.toFixed(1)} GB`;
  }
  if (safe >= 1024 * 1024) {
    const value = safe / (1024 * 1024);
    return `${Number.isInteger(value) ? value : value.toFixed(1)} MB`;
  }
  if (safe >= 1024) {
    const value = safe / 1024;
    return `${Number.isInteger(value) ? value : value.toFixed(1)} KB`;
  }
  return `${safe} B`;
}

export function fullBackupLimitsSummary(limits: FullBackupLimits): string {
  const ratio = Number.isFinite(limits.full_backup_max_compression_ratio)
    ? limits.full_backup_max_compression_ratio
    : DEFAULT_FULL_BACKUP_LIMITS.full_backup_max_compression_ratio;
  const ratioLabel = Number.isInteger(ratio) ? String(ratio) : ratio.toFixed(1);
  return (
    `Limits: archive up to ${formatFullBackupLimit(limits.full_backup_max_bytes)}, ` +
    `${formatFullBackupLimit(limits.full_backup_max_uncompressed_bytes)} total uncompressed, ` +
    `${limits.full_backup_max_files.toLocaleString('en-IN')} files and a ${ratioLabel}:1 ` +
    'maximum compression ratio. Larger or unsafe archives are rejected before any changes.'
  );
}

export function parseFullBackupDownloadError(bodyText: string): string | null {
  const trimmed = bodyText.trim();
  if (!trimmed) return null;
  try {
    const parsed: unknown = JSON.parse(trimmed);
    if (parsed && typeof parsed === 'object' && 'detail' in parsed) {
      const detail = (parsed as { detail?: unknown }).detail;
      if (typeof detail === 'string' && detail.trim()) return detail.trim();
      if (Array.isArray(detail)) {
        const messages = detail
          .map((item) =>
            item && typeof item === 'object' && typeof (item as { msg?: unknown }).msg === 'string'
              ? (item as { msg: string }).msg
              : '',
          )
          .filter(Boolean);
        if (messages.length > 0) return messages.join(' ');
      }
    }
  } catch {
    // Not JSON: fall through to a plain-text/HTML error body.
  }
  const text = trimmed
    .replace(/<[^>]+>/g, ' ')
    .replace(/\s+/g, ' ')
    .trim();
  const bounded = text.slice(0, 240);
  return bounded
    ? `Could not download the full backup: ${bounded}`
    : 'Could not download the full backup. Please try again.';
}

export function orphanUploadWarning(count: number): string | null {
  if (!Number.isFinite(count) || count <= 0) return null;
  const omitted = Math.trunc(count);
  return (
    `${omitted} unreferenced upload file${omitted === 1 ? '' : 's'} found in storage ` +
    `${omitted === 1 ? 'is' : 'are'} omitted from full backups. Run cleanup-uploads to remove ` +
    `${omitted === 1 ? 'it' : 'them'}.`
  );
}

export type FullRestoreField = 'file' | 'confirmation' | 'password';

export interface FullRestoreValidationInput {
  fileName: string | null;
  fileSize: number | null;
  confirmation: string;
  password: string;
  maxBytes?: number;
}

export interface FullRestoreValidationIssue {
  field: FullRestoreField;
  message: string;
}

export function validateFullRestoreForm(
  input: FullRestoreValidationInput,
): FullRestoreValidationIssue | null {
  if (!input.fileName) {
    return { field: 'file', message: 'Choose a full backup .zip file to restore.' };
  }
  if (!/\.zip$/i.test(input.fileName)) {
    return {
      field: 'file',
      message: 'Choose a full backup .zip file downloaded from Wealth Tracker.',
    };
  }
  if (input.fileSize !== null && input.fileSize <= 0) {
    return { field: 'file', message: 'The selected full backup file is empty.' };
  }
  if (
    input.fileSize !== null &&
    input.maxBytes !== undefined &&
    input.fileSize > input.maxBytes
  ) {
    return {
      field: 'file',
      message: `That file is larger than the ${formatFullBackupLimit(input.maxBytes)} full backup limit.`,
    };
  }
  if (input.confirmation !== FULL_RESTORE_CONFIRMATION) {
    return {
      field: 'confirmation',
      message:
        'Type REPLACE exactly to confirm replacing this household ledger and uploaded files.',
    };
  }
  if (!input.password) {
    return {
      field: 'password',
      message: 'Enter your current account password to confirm the restore.',
    };
  }
  return null;
}
