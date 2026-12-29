export type TransferTabId = 'backup' | 'restore' | 'csv';

export interface TransferTabMeta {
  id: TransferTabId;
  label: string;
  hint: string;
}

export const TRANSFER_TABS: readonly TransferTabMeta[] = [
  { id: 'backup', label: 'Backup', hint: 'Choose a format' },
  { id: 'restore', label: 'Restore', hint: 'Bring data back' },
  { id: 'csv', label: 'CSV tools', hint: 'Per-module data' },
];

export type BackupChoiceId = 'full' | 'json';

export interface BackupChoiceMeta {
  id: BackupChoiceId;
  title: string;
  badge: string;
  summary: string;
  includes: readonly string[];
  excludes: readonly string[];
  action: string;
}

export const BACKUP_CHOICES: readonly BackupChoiceMeta[] = [
  {
    id: 'full',
    title: 'Full backup (with images & documents)',
    badge: 'Complete archive',
    summary:
      'Best for moving to a new instance or keeping a complete household backup. Includes the ledger plus every uploaded image and attached document. Login credentials and sessions are never included.',
    includes: [
      'Household ledger: assets, loans, insurance, credit cards, expenses, goals, income, views and history',
      'Uploaded asset images',
      'Attached documents and files',
    ],
    excludes: [
      'Login accounts, sessions, API tokens and global metal rates',
    ],
    action: 'Download full backup',
  },
  {
    id: 'json',
    title: 'JSON backup (no media)',
    badge: 'Lightweight',
    summary:
      'Best for a quick, compact copy of the ledger or moving data without uploaded files. Uploaded images and documents are not included; their metadata stays in the JSON only.',
    includes: [
      'Household ledger: assets, loans, insurance, credit cards, expenses, goals, income, views and history',
      'Portable, human-readable JSON file',
    ],
    excludes: [
      'Uploaded images and document files (metadata only)',
    ],
    action: 'Download JSON backup',
  },
];

export function backupChoiceById(id: BackupChoiceId): BackupChoiceMeta {
  const choice = BACKUP_CHOICES.find((item) => item.id === id);
  if (!choice) throw new Error(`Unknown backup choice: ${id}`);
  return choice;
}
