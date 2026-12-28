export type AssetPanelId =
  | 'details'
  | 'media'
  | 'edit'
  | 'deposit'
  | 'property-rate'
  | 'valuation'
  | 'purchases'
  | 'sale'
  | 'investment-statement'
  | 'units-nav'
  | 'members'
  | 'monthly-plan';

export type LoanPanelId =
  | 'details'
  | 'schedule'
  | 'record-payment'
  | 'prepayment'
  | 'payments'
  | 'close'
  | 'edit'
  | 'documents';

export type BusinessPanelId = 'transactions' | 'profit' | 'members' | 'edit';

export interface DetailCardMeta<T extends string> {
  id: T;
  label: string;
  summary: string;
  action: string;
}

export interface DetailGroupMeta<T extends string> {
  id: string;
  label: string;
  description: string;
  cards: DetailCardMeta<T>[];
}

export const ASSET_PANEL_META: Record<AssetPanelId, DetailCardMeta<AssetPanelId>> = {
  details: {
    id: 'details',
    label: 'Asset details',
    summary: 'Category, ownership, XIRR, value dates and notes.',
    action: 'View full details',
  },
  media: {
    id: 'media',
    label: 'Media & documents',
    summary: 'Uploaded photos, attached documents and files.',
    action: 'Open media',
  },
  edit: {
    id: 'edit',
    label: 'Edit asset',
    summary: 'Update name, category, ownership, notes and value details.',
    action: 'Edit asset',
  },
  deposit: {
    id: 'deposit',
    label: 'Deposit summary',
    summary: 'Terms, maturity progress and accrued interest.',
    action: 'View deposit summary',
  },
  'property-rate': {
    id: 'property-rate',
    label: 'Property rate',
    summary: 'Current rate per sq.ft, area valuation and rate history.',
    action: 'Manage property rate',
  },
  valuation: {
    id: 'valuation',
    label: 'Update valuation',
    summary: 'Record a manual current value and valuation note.',
    action: 'Update valuation',
  },
  purchases: {
    id: 'purchases',
    label: 'Purchases',
    summary: 'Purchase lots, grams and invested cost.',
    action: 'Manage purchases',
  },
  sale: {
    id: 'sale',
    label: 'Record sale',
    summary: 'Sell this asset and calculate realised gain or loss.',
    action: 'Record sale',
  },
  'investment-statement': {
    id: 'investment-statement',
    label: 'Investment statement',
    summary: 'Contributions, redemptions, value updates and add entries.',
    action: 'Open statement',
  },
  'units-nav': {
    id: 'units-nav',
    label: 'Units & NAV',
    summary: 'Track quantity and NAV per unit with valuation history.',
    action: 'Manage units & NAV',
  },
  members: {
    id: 'members',
    label: 'By family member',
    summary: 'Ownership shares applied to each member’s investment sub-ledger.',
    action: 'Review member ledgers',
  },
  'monthly-plan': {
    id: 'monthly-plan',
    label: 'Monthly investment',
    summary: 'Set or change the fixed monthly contribution.',
    action: 'Manage monthly plan',
  },
};

export const LOAN_PANEL_META: Record<LoanPanelId, DetailCardMeta<LoanPanelId>> = {
  details: {
    id: 'details',
    label: 'Loan details',
    summary: 'Lender, principal, rate, tenure, family member and closure details.',
    action: 'View full details',
  },
  schedule: {
    id: 'schedule',
    label: 'Payment schedule',
    summary: 'Upcoming EMIs, principal, interest and balance.',
    action: 'View schedule',
  },
  'record-payment': {
    id: 'record-payment',
    label: 'Record payment',
    summary: 'Record a scheduled EMI due, partial/custom amount or dated payment.',
    action: 'Record payment',
  },
  prepayment: {
    id: 'prepayment',
    label: 'Prepayment',
    summary: 'Pay a lump sum toward outstanding principal (separate from regular EMI).',
    action: 'Record prepayment',
  },
  payments: {
    id: 'payments',
    label: 'Payments',
    summary: 'Review, edit or remove recorded payments and prepayments.',
    action: 'View payments',
  },
  close: {
    id: 'close',
    label: 'Close loan',
    summary: 'Settle the loan and stop counting it as a liability.',
    action: 'Close loan',
  },
  edit: {
    id: 'edit',
    label: 'Edit loan',
    summary: 'Update loan name, lender, owner or terms.',
    action: 'Edit loan',
  },
  documents: {
    id: 'documents',
    label: 'Documents',
    summary: 'Loan agreements and supporting files.',
    action: 'Open documents',
  },
};

export const BUSINESS_PANEL_META: Record<BusinessPanelId, DetailCardMeta<BusinessPanelId>> = {
  transactions: {
    id: 'transactions',
    label: 'Transactions',
    summary: 'Record investments, profit earned and capital withdrawals.',
    action: 'Open transactions',
  },
  profit: {
    id: 'profit',
    label: 'Profit history',
    summary: 'Month-by-month profit, capital movement and returns.',
    action: 'View profit history',
  },
  members: {
    id: 'members',
    label: 'Family members',
    summary: 'Capital balance, ownership share and returns per family member.',
    action: 'Review members',
  },
  edit: {
    id: 'edit',
    label: 'Edit business',
    summary: 'Update name, ownership, chart class and notes.',
    action: 'Edit business',
  },
};

export interface AssetOverviewInput {
  status: 'active' | 'sold' | 'archived' | string;
  isInvestment: boolean;
  isUnitsNavCategory: boolean;
  isMetal: boolean;
  isJewellery: boolean;
  isRealEstate: boolean;
  isRateDrivenRealEstate: boolean;
  hasDepositSummary: boolean;
}

function assetCard(id: AssetPanelId): DetailCardMeta<AssetPanelId> {
  return ASSET_PANEL_META[id];
}

export function assetOverviewGroups(input: AssetOverviewInput): DetailGroupMeta<AssetPanelId>[] {
  const active = input.status === 'active';
  const groups: DetailGroupMeta<AssetPanelId>[] = [];
  const manageIds: AssetPanelId[] = [];

  if (active) {
    if (input.isInvestment) {
      manageIds.push('investment-statement');
      if (input.isUnitsNavCategory) manageIds.push('units-nav');
      manageIds.push('members', 'monthly-plan');
    } else {
      if (input.isRealEstate) {
        manageIds.push('property-rate');
        if (!input.isRateDrivenRealEstate) manageIds.push('valuation');
      } else if (input.isMetal) {
        manageIds.push('purchases');
      } else if (input.isJewellery) {
        // Jewellery is valued from weight and live metal rates; only sale is available below.
      } else if (input.hasDepositSummary) {
        manageIds.push('deposit');
      } else {
        manageIds.push('valuation');
      }
      manageIds.push('sale');
    }
  }

  if (manageIds.length > 0) {
    groups.push({
      id: 'manage',
      label: input.isInvestment ? 'Investment account' : 'Value & records',
      description: input.isInvestment
        ? 'Statement, units, member sub-ledgers and the monthly plan.'
        : 'Valuation, purchases and lifecycle actions for this asset.',
      cards: manageIds.map(assetCard),
    });
  }

  groups.push({
    id: 'records',
    label: 'Details & records',
    description: 'Key facts, media, attachments and asset metadata.',
    cards: (['details', 'media', 'edit'] as const).map(assetCard),
  });

  return groups;
}

export function availableAssetPanels(input: AssetOverviewInput): AssetPanelId[] {
  return assetOverviewGroups(input).flatMap((group) => group.cards.map((card) => card.id));
}

export interface LoanOverviewInput {
  status: 'active' | 'closed' | string;
  hasPayments: boolean;
}

function loanCard(id: LoanPanelId): DetailCardMeta<LoanPanelId> {
  return LOAN_PANEL_META[id];
}

export function loanOverviewGroups(input: LoanOverviewInput): DetailGroupMeta<LoanPanelId>[] {
  const active = input.status === 'active';
  const groups: DetailGroupMeta<LoanPanelId>[] = [];
  const repaymentIds: LoanPanelId[] = [];

  if (active) {
    repaymentIds.push('schedule', 'record-payment', 'prepayment');
    if (input.hasPayments) repaymentIds.push('payments');
    repaymentIds.push('close');
  } else if (input.hasPayments) {
    repaymentIds.push('payments');
  }

  if (repaymentIds.length > 0) {
    groups.push({
      id: 'repayments',
      label: active ? 'Repayments' : 'Payment history',
      description: active
        ? 'View the EMI schedule, record payments, make a principal prepayment or close the loan.'
        : 'Recorded payments for this closed loan are kept read-only.',
      cards: repaymentIds.map(loanCard),
    });
  }

  groups.push({
    id: 'records',
    label: 'Loan details & records',
    description: 'Key facts, agreements and supporting documents.',
    cards: (['details', 'edit', 'documents'] as const).map(loanCard),
  });

  return groups;
}

export function availableLoanPanels(input: LoanOverviewInput): LoanPanelId[] {
  return loanOverviewGroups(input).flatMap((group) => group.cards.map((card) => card.id));
}

function businessCard(id: BusinessPanelId): DetailCardMeta<BusinessPanelId> {
  return BUSINESS_PANEL_META[id];
}

export function businessOverviewGroups(): DetailGroupMeta<BusinessPanelId>[] {
  return [
    {
      id: 'ledger',
      label: 'Capital account',
      description: 'Transactions, monthly profit history and family member accounts.',
      cards: (['transactions', 'profit', 'members'] as const).map(businessCard),
    },
    {
      id: 'manage',
      label: 'Business settings',
      description: 'Name, ownership, chart class and notes.',
      cards: (['edit'] as const).map(businessCard),
    },
  ];
}

export function availableBusinessPanels(): BusinessPanelId[] {
  return businessOverviewGroups().flatMap((group) => group.cards.map((card) => card.id));
}
