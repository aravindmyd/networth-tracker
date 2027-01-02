export interface CsvExportModuleOption {
  value: string;
  label: string;
}

export const CSV_MODULES: readonly CsvExportModuleOption[] = [
  { value: 'assets', label: 'Assets' },
  { value: 'valuations', label: 'Asset valuations' },
  { value: 'loans', label: 'Loans' },
  { value: 'loan_payments', label: 'Loan payments' },
  { value: 'insurance', label: 'Insurance policies' },
  { value: 'premiums', label: 'Insurance premiums' },
  { value: 'income', label: 'Monthly income' },
  { value: 'expenses', label: 'Expenses' },
  { value: 'credit_cards', label: 'Credit cards' },
  { value: 'credit_card_bills', label: 'Credit card bills' },
  { value: 'business_transactions', label: 'Business transactions' },
  { value: 'investment_transactions', label: 'Investment transactions' },
  { value: 'snapshots', label: 'Monthly snapshots' },
  { value: 'owners', label: 'Family members' },
  { value: 'custom_views', label: 'Custom views' },
  { value: 'goals', label: 'Goals' },
];

export const CSV_IMPORT_MODULES = [
  {
    value: 'assets',
    label: 'Assets',
    hint: 'Required columns: category, name. Money is integer paise; owner_allocations and details are JSON objects. owner_allocations is blank or {} for Unassigned, or a split of existing household members with positive whole-number percentages totaling 100. Each row adds a new active asset.',
  },
  {
    value: 'valuations',
    label: 'Asset valuations',
    hint: 'Required columns: asset_name, value_paise. asset_name must uniquely match an active asset in this household; source defaults to manual. Each row appends history, but backdated rows do not roll back a newer current value or valuation date. Business and investment-ledger assets are rejected.',
  },
  {
    value: 'loans',
    label: 'Loans',
    hint: 'Required columns: name, principal_paise. Rates are percentages (e.g. 10.5); collateral is a JSON object and owner must already exist. Each row adds a new loan with a generated schedule.',
  },
  {
    value: 'loan_payments',
    label: 'Loan payments',
    hint: 'Required columns: loan_name, amount_paise. loan_name must uniquely match an active loan; amount is positive, dates cannot be in the future, and rows for a loan must be non-decreasing by date within the file. principal_paise and interest_paise are optional pairs, is_prepayment uses true/false, prepayments cannot exceed outstanding principal or carry fees, and regular-loan recast mode is reduce_tenure (default) or reduce_emi. Payments update balances and prepayments recast schedules.',
  },
  {
    value: 'insurance',
    label: 'Insurance policies',
    hint: 'Required column: name. Categories: life, health, vehicle, other. Frequencies: monthly, quarterly, half_yearly, semi_annual, annual, yearly, biennial, triennial. due_rule is a JSON object and owner must already exist. Imported policies start active.',
  },
  {
    value: 'premiums',
    label: 'Insurance premiums',
    hint: 'Required columns: policy_name, amount_paise. policy_name must uniquely match an active policy; amount is positive, dates cannot be in the future, and rows for a policy must be non-decreasing by date within the file. Historical/backdated rows (before next due and today) append history without advancing next_due_on; current or overdue payments advance it.',
  },
  {
    value: 'income',
    label: 'Monthly income',
    hint: 'Required columns: month (YYYY-MM), take_home_paise. Owner must already exist or be blank for unassigned. Existing rows for the same month and owner are updated.',
  },
  {
    value: 'owners',
    label: 'Family members',
    hint: 'Required column: name; active is true or false (default true). Adds new family members; existing household names are rejected as duplicates, even when the existing owner is inactive.',
  },
  {
    value: 'expenses',
    label: 'Expenses',
    hint: 'Required columns: on, label, amount_paise. Optional: category (must match an existing expense category), owner (must already exist), payment_method (upi, bank, cash, credit_card, debit_card or other; default upi), asset_name and credit_card_name (must uniquely match records in this household), note, and external_ref. Re-importing rows with the same external_ref (or the same content) is skipped by dedupe.',
  },
  {
    value: 'credit_cards',
    label: 'Credit cards',
    hint: 'Required columns: name, due_day (1-31). Optional: issuer, last4 (4 digits), owner (must already exist), credit_limit_paise, statement_day, annual_fee_paise, fee_waiver_spend_paise, fee_renewal_month (1-12), notes, status (active or closed). Each row adds a new card; names must be unique within the household. Statement passwords are not imported from CSV.',
  },
  {
    value: 'credit_card_bills',
    label: 'Credit card bills',
    hint: 'Required columns: card_name, billing_month (YYYY-MM), statement_amount_paise. card_name must match an existing card. Optional: statement_date, due_date (defaults from the card due day), paid_amount_paise (default 0), paid_on, paid_via_app, note. Each card can have one bill per month; an existing bill is a row error and is not overwritten by import.',
  },
  {
    value: 'goals',
    label: 'Goals',
    hint: 'Required columns: name, target_amount_paise. Optional: target_date (YYYY-MM-DD), owner (must already exist), status (active, achieved, paused or archived; default active), notes, sort_order (default 0), links (JSON array of objects with link_type, asset_name or asset_id, category and allocation_pct 1-100; link_type may be inferred from the target). Existing goals with the same case-insensitive name are updated in place with links replaced; duplicate names in the file are row errors.',
  },
  {
    value: 'business_transactions',
    label: 'Business transactions',
    hint: 'Required columns: asset_name, kind, amount_paise. asset_name must uniquely match an active business asset in this household. kind is investment, profit or capital_withdrawal; owner must already exist or be blank; on defaults to today and cannot be in the future; reinvested_paise defaults 0 and is only allowed for profit (at most amount_paise). Rows append ledger entries and enforce non-negative capital balances.',
  },
  {
    value: 'investment_transactions',
    label: 'Investment transactions',
    hint: 'Required columns: asset_name, kind, amount_paise. asset_name must uniquely match an active NPS, EPF, stocks or mutual funds asset. kind is investment, redemption or value_update; on defaults to today and cannot be in the future; amount_paise is positive for investment/redemption and non-negative for value_update. units and nav_paise are optional together for stocks or mutual funds value_update rows only, and their rounded product must equal amount_paise. Rows append ledger entries with replay and value-update validation.',
  },
  {
    value: 'snapshots',
    label: 'Monthly snapshots',
    hint: 'Required columns: month (YYYY-MM), assets_paise, liabilities_paise. Optional: source (default manual), net_worth_paise (derived as assets minus liabilities when blank; must match when supplied), invested_paise (default 0), note, locked (true or false; default false). Existing unlocked months are updated; existing locked months are skipped with a warning; duplicate months in the file are row errors.',
  },
  {
    value: 'custom_views',
    label: 'Custom views',
    hint: 'Required columns: name, members. name must be unique per household (case-insensitive, max 80); members is a JSON array of existing household family member names (blank entries ignored, duplicates removed, at least one required). Existing views with the same name are skipped with a warning; duplicate names in the file are row errors.',
  },
] as const;

export type CsvImportModule = (typeof CSV_IMPORT_MODULES)[number]['value'];

export const CSV_COLUMNS: Record<CsvImportModule, readonly string[]> = {
  assets: ['category', 'name', 'owner_allocations', 'acquired_on', 'invested_paise', 'current_value_paise', 'monthly_investment_paise', 'units', 'nav_paise', 'valuation_on', 'notes', 'details'],
  valuations: ['asset_name', 'on', 'value_paise', 'source', 'note'],
  loans: ['type', 'name', 'lender', 'owner', 'principal_paise', 'annual_rate_pct', 'tenure_months', 'emi_paise', 'first_due_on', 'start_on', 'maturity_on', 'opening_paid_instalments', 'collateral'],
  loan_payments: ['loan_name', 'on', 'amount_paise', 'principal_paise', 'interest_paise', 'fees_paise', 'mode', 'note', 'is_prepayment'],
  insurance: ['category', 'name', 'owner', 'insurer', 'policy_no', 'covered', 'sum_insured_paise', 'premium_paise', 'frequency', 'due_rule', 'next_due_on'],
  premiums: ['policy_name', 'on', 'amount_paise', 'period_covered', 'note'],
  income: ['month', 'owner', 'take_home_paise'],
  owners: ['name', 'active'],
  expenses: ['on', 'label', 'amount_paise', 'category', 'owner', 'payment_method', 'asset_name', 'credit_card_name', 'note', 'external_ref'],
  credit_cards: ['name', 'issuer', 'last4', 'owner', 'credit_limit_paise', 'statement_day', 'due_day', 'annual_fee_paise', 'fee_waiver_spend_paise', 'fee_renewal_month', 'notes', 'status'],
  credit_card_bills: ['card_name', 'billing_month', 'statement_date', 'due_date', 'statement_amount_paise', 'paid_amount_paise', 'paid_on', 'paid_via_app', 'note'],
  goals: ['name', 'target_amount_paise', 'target_date', 'owner', 'status', 'notes', 'sort_order', 'links'],
  business_transactions: ['asset_name', 'kind', 'owner', 'on', 'amount_paise', 'reinvested_paise', 'note'],
  investment_transactions: ['asset_name', 'kind', 'on', 'amount_paise', 'units', 'nav_paise', 'note'],
  snapshots: ['month', 'source', 'assets_paise', 'liabilities_paise', 'net_worth_paise', 'invested_paise', 'note', 'locked'],
  custom_views: ['name', 'members'],
};

export const CSV_REQUIRED_COLUMNS: Record<CsvImportModule, readonly string[]> = {
  assets: ['category', 'name'], valuations: ['asset_name', 'value_paise'],
  loans: ['name', 'principal_paise'], loan_payments: ['loan_name', 'amount_paise'],
  insurance: ['name'], premiums: ['policy_name', 'amount_paise'],
  income: ['month', 'take_home_paise'], owners: ['name'],
  expenses: ['on', 'label', 'amount_paise'],
  credit_cards: ['name', 'due_day'],
  credit_card_bills: ['card_name', 'billing_month', 'statement_amount_paise'],
  goals: ['name', 'target_amount_paise'],
  business_transactions: ['asset_name', 'kind', 'amount_paise'],
  investment_transactions: ['asset_name', 'kind', 'amount_paise'],
  snapshots: ['month', 'assets_paise', 'liabilities_paise'],
  custom_views: ['name', 'members'],
};
