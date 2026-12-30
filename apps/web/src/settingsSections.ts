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
  | 'appearance'
  | 'pwa-install'
  | 'app-updates';

export type SettingsGroupId =
  | 'household'
  | 'categories-data'
  | 'account-security'
  | 'app';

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
    id: 'household',
    label: 'Household',
    description: 'Household profile, family members, custom views and monthly income.',
  },
  {
    id: 'categories-data',
    label: 'Categories & data',
    description: 'Expense categories, budgets, metal rates and backups.',
  },
  {
    id: 'account-security',
    label: 'Account & security',
    description: 'Login accounts, access roles, sessions, password and agent tokens.',
  },
  {
    id: 'app',
    label: 'App & updates',
    description: 'Theme preference, install options and version updates.',
  },
];

export const SETTINGS_SECTIONS: readonly SettingsSectionMeta[] = [
  {
    id: 'household',
    group: 'household',
    label: 'Household details',
    summary: 'Your access role, household ID and card bill liability setting.',
    action: 'View household details',
  },
  {
    id: 'owners',
    group: 'household',
    label: 'Family members',
    summary: 'People and “Joint” for assigning assets, loans, insurance and income.',
    action: 'Manage family members',
  },
  {
    id: 'views',
    group: 'household',
    label: 'Custom views',
    summary: 'Group family members into shared views for combined net worth.',
    action: 'Manage custom views',
  },
  {
    id: 'income',
    group: 'household',
    label: 'Monthly income',
    summary: 'Take-home pay per family member for savings rate and EMI ratio.',
    action: 'Update income',
  },
  {
    id: 'expense-categories',
    group: 'categories-data',
    label: 'Expense categories',
    summary: 'Classify categories as Needs, Wants, or excluded and set monthly budgets.',
    action: 'Manage categories',
  },
  {
    id: 'metal-rates',
    group: 'categories-data',
    label: 'Metal rates',
    summary: 'Gold, silver and platinum rates used to value jewellery and bullion.',
    action: 'Review metal rates',
  },
  {
    id: 'import-export',
    group: 'categories-data',
    label: 'Import & export',
    summary: 'Back up ledger JSON, download a full ZIP with media, or import CSV data.',
    action: 'Open backups',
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
    id: 'appearance',
    group: 'app',
    label: 'Appearance',
    summary: 'Choose System, Light or Dark theme for this device.',
    action: 'Change theme',
  },
  {
    id: 'app-updates',
    group: 'app',
    label: 'App updates',
    summary: 'Check client and server versions, then reload after an update.',
    action: 'Check for updates',
  },
  {
    id: 'pwa-install',
    group: 'app',
    label: 'Install app',
    summary: 'Add Wealth Tracker to this device for quick, full-screen access.',
    action: 'Install app',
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
