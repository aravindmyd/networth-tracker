export type SettingsSectionId =
  | 'household'
  | 'owners'
  | 'views'
  | 'income'
  | 'expense-categories'
  | 'metal-rates'
  | 'import-export'
  | 'members'
  | 'sessions'
  | 'change-password'
  | 'agent'
  | 'pwa-install'
  | 'app-updates';

export type SettingsGroupId = 'household-data' | 'account-security' | 'app';

export interface SettingsGroupMeta {
  id: SettingsGroupId;
  label: string;
  description: string;
}

export interface SettingsSectionMeta {
  id: SettingsSectionId;
  group: SettingsGroupId;
  label: string;
  summary: string;
  action: string;
}

export const SETTINGS_GROUPS: readonly SettingsGroupMeta[] = [
  {
    id: 'household-data',
    label: 'Household data',
    description: 'Family members, shared views, income, metal rates and backups.',
  },
  {
    id: 'account-security',
    label: 'Account & security',
    description: 'Login accounts, access roles, sign-in sessions, password and agent tokens.',
  },
  {
    id: 'app',
    label: 'App',
    description: 'Install Wealth Tracker on this device and check for app updates.',
  },
];

export const SETTINGS_SECTIONS: readonly SettingsSectionMeta[] = [
  {
    id: 'owners',
    group: 'household-data',
    label: 'Family members',
    summary: 'People and “Joint” for assigning assets, loans, insurance and income (no login needed).',
    action: 'Manage family members',
  },
  {
    id: 'views',
    group: 'household-data',
    label: 'Custom views',
    summary: 'Group family members into shared views for combined net worth, assets and loans.',
    action: 'Manage custom views',
  },
  {
    id: 'income',
    group: 'household-data',
    label: 'Monthly income',
    summary: 'Take-home pay per family member for savings rate and EMI ratio.',
    action: 'Update income',
  },
  {
    id: 'expense-categories',
    group: 'household-data',
    label: 'Expense categories',
    summary: 'Add expense categories and classify them as Needs, Wants, or excluded.',
    action: 'Manage categories',
  },
  {
    id: 'metal-rates',
    group: 'household-data',
    label: 'Metal rates',
    summary: 'Gold, silver and platinum rates used to value jewellery and bullion.',
    action: 'Review metal rates',
  },
  {
    id: 'import-export',
    group: 'household-data',
    label: 'Import & export',
    summary: 'Back up ledger JSON, download a full ZIP with media, or import CSV data.',
    action: 'Open backups',
  },
  {
    id: 'household',
    group: 'account-security',
    label: 'Household details',
    summary: 'Your access role, household ID and whether unpaid card bills count as liabilities.',
    action: 'View household details',
  },
  {
    id: 'members',
    group: 'account-security',
    label: 'Members & access',
    summary: 'Invite login accounts, change access roles and control sign-in access.',
    action: 'Manage members & access',
  },
  {
    id: 'sessions',
    group: 'account-security',
    label: 'Sessions',
    summary: 'Review devices signed in to your account and revoke any you do not recognise.',
    action: 'Review sessions',
  },
  {
    id: 'change-password',
    group: 'account-security',
    label: 'Change password',
    summary: 'Update your password and sign out other active sessions.',
    action: 'Change password',
  },
  {
    id: 'agent',
    group: 'account-security',
    label: 'Agent access',
    summary: 'Review MCP OAuth grants, create REST agent tokens and copy API endpoints.',
    action: 'Manage agent access',
  },
  {
    id: 'pwa-install',
    group: 'app',
    label: 'Install app',
    summary: 'Add Wealth Tracker to this device for quick, full-screen access.',
    action: 'Install app',
  },
  {
    id: 'app-updates',
    group: 'app',
    label: 'App updates',
    summary: 'Check the web app and server versions, then reload after a server update.',
    action: 'Check for updates',
  },
];

export function settingsSectionById(
  id: string | null | undefined,
): SettingsSectionMeta | undefined {
  if (!id) return undefined;
  return SETTINGS_SECTIONS.find((section) => section.id === id);
}

export const DEFAULT_SETTINGS_SECTION_ID: SettingsSectionId = 'household';

export function settingsSectionsByGroup(groupId: SettingsGroupId): SettingsSectionMeta[] {
  return SETTINGS_SECTIONS.filter((section) => section.group === groupId);
}

export function resolveSettingsSectionId(
  idOrHash: string | null | undefined,
): SettingsSectionId {
  const raw = (idOrHash ?? '').replace(/^#/, '');
  return settingsSectionById(raw)?.id ?? DEFAULT_SETTINGS_SECTION_ID;
}

function normalizeSearchText(value: string): string {
  return value.trim().toLowerCase().replace(/\s+/g, ' ');
}

export function filterSettingsSections(query: string): SettingsSectionMeta[] {
  const terms = normalizeSearchText(query).split(' ').filter(Boolean);
  if (terms.length === 0) return [...SETTINGS_SECTIONS];
  return SETTINGS_SECTIONS.filter((section) => {
    const group = SETTINGS_GROUPS.find((item) => item.id === section.group);
    const haystack = normalizeSearchText(
      [section.label, section.summary, section.action, group?.label ?? ''].join(' '),
    );
    return terms.every((term) => haystack.includes(term));
  });
}
