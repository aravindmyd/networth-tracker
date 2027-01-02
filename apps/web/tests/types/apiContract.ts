// Compile-time guards for request enums, nullability and dictionary strictness.
// This file is included by tsconfig.json (npm run typecheck/build); it is not bundled.
import type {
  ApiErrorEnvelope,
  ApiValidationIssue,
  Asset,
  AssetCreateInput,
  AssetUpdateInput,
  FullBackupConfig,
  FullBackupStatus,
  HouseholdInviteInput,
  HouseholdRole,
  HouseholdUserUpdate,
  InviteAcceptInput,
  Loan,
  LoanCreateInput,
  LoanUpdateInput,
  PolicyCategory,
  PolicyCreateInput,
  PolicyUpdateInput,
  PremiumFrequency,
} from '../../src/api';

export const policyCategories: PolicyCategory[] = ['life', 'health', 'vehicle', 'other'];
export const premiumFrequencies: PremiumFrequency[] = [
  'monthly',
  'quarterly',
  'half_yearly',
  'annual',
  'biennial',
  'triennial',
];

// Valid policy payloads.
export const validPolicyCreate: PolicyCreateInput = {
  name: 'Term life',
  category: 'life',
  frequency: 'annual',
  owner: null,
};
export const validPolicyCreateWithoutFrequency: PolicyCreateInput = {
  name: 'Health cover',
  category: 'health',
};
export const validPolicyUpdate: PolicyUpdateInput = {
  category: 'vehicle',
  frequency: 'monthly',
  owner: null,
};
export const validPolicyUpdateEmpty: PolicyUpdateInput = {};

// Missing or widened policy enums must fail to compile.
// @ts-expect-error category is required on PolicyCreateInput
export const policyCreateMissingCategory: PolicyCreateInput = { name: 'Term life' };
// @ts-expect-error arbitrary category is not PolicyCategory
export const policyCreateBadCategory: PolicyCreateInput = { name: 'Term life', category: 'travel' };
// @ts-expect-error arbitrary frequency is not PremiumFrequency
export const policyCreateBadFrequency: PolicyCreateInput = { name: 'Term life', category: 'life', frequency: 'weekly' };
// @ts-expect-error category is not nullable on create
export const policyCreateNullCategory: PolicyCreateInput = { name: 'Term life', category: null };
// @ts-expect-error arbitrary category is not PolicyCategory on update
export const policyUpdateBadCategory: PolicyUpdateInput = { category: 'travel' };
// @ts-expect-error arbitrary frequency is not PremiumFrequency on update
export const policyUpdateBadFrequency: PolicyUpdateInput = { frequency: 'weekly' };
// @ts-expect-error category is not nullable on update (prior contract)
export const policyUpdateNullCategory: PolicyUpdateInput = { category: null };
// @ts-expect-error frequency is not nullable on update (prior contract)
export const policyUpdateNullFrequency: PolicyUpdateInput = { frequency: null };

// Dictionary fields must expose unknown values (not any) and preserve prior nullability.
type IsAny<T> = 0 extends 1 & T ? true : false;
type DictionaryValue<T> = NonNullable<T> extends Record<string, infer V> ? V : never;
type Expect<T extends true> = T;

export type AssetDetailsNotAny = Expect<
  IsAny<DictionaryValue<Asset['details']>> extends false ? true : false
>;
export type AssetCreateDetailsNotAny = Expect<
  IsAny<DictionaryValue<AssetCreateInput['details']>> extends false ? true : false
>;
export type AssetUpdateDetailsNotAny = Expect<
  IsAny<DictionaryValue<AssetUpdateInput['details']>> extends false ? true : false
>;
export type LoanCollateralNotAny = Expect<
  IsAny<DictionaryValue<Loan['collateral']>> extends false ? true : false
>;
export type LoanCreateCollateralNotAny = Expect<
  IsAny<DictionaryValue<LoanCreateInput['collateral']>> extends false ? true : false
>;
export type LoanUpdateCollateralNotAny = Expect<
  IsAny<DictionaryValue<LoanUpdateInput['collateral']>> extends false ? true : false
>;

export const unknownRecord: Record<string, unknown> = { anyKey: 'value' };
export const validAssetCreate: AssetCreateInput = {
  category: 'business',
  name: 'Shop',
  details: unknownRecord,
};
export const validAssetUpdate: AssetUpdateInput = { details: unknownRecord };
export const validLoanCreate: LoanCreateInput = {
  name: 'Home loan',
  principal_paise: 1000,
  collateral: unknownRecord,
};
export const validLoanUpdate: LoanUpdateInput = { collateral: unknownRecord };

// @ts-expect-error nested details are not nullable on update (prior contract)
export const nullAssetUpdateDetails: AssetUpdateInput = { details: null };
// @ts-expect-error collateral is not nullable on update (prior contract)
export const nullLoanUpdateCollateral: LoanUpdateInput = { collateral: null };

// Error-envelope contracts: typed validation issues, no bare any details.
export const validApiValidationIssue: ApiValidationIssue = {
  type: 'missing',
  loc: ['body', 'email'],
  msg: 'Field required',
};
export const invalidApiValidationIssueLoc: ApiValidationIssue = {
  type: 'missing',
  // @ts-expect-error loc entries must be strings or numbers
  loc: [{ bad: true }],
  msg: 'Field required',
};
// @ts-expect-error msg is required on validation issues
export const missingApiValidationIssueMsg: ApiValidationIssue = { type: 'missing', loc: ['body'] };
export const validApiErrorEnvelope: ApiErrorEnvelope = {
  error: {
    code: 'validation_error',
    message: 'Request validation failed',
    details: [validApiValidationIssue],
    request_id: 'req_test',
  },
  detail: [validApiValidationIssue],
};
export const validApiErrorEnvelopeExtension: ApiErrorEnvelope = {
  error: {
    code: 'domain_error',
    message: 'Rule failed',
    details: { field: 'amount' },
    request_id: 'req_test',
  },
  detail: 'Rule failed',
};
export type ErrorDetailsNotAny = Expect<
  IsAny<ApiErrorEnvelope['error']['details']> extends false ? true : false
>;

// Full-backup response contracts are generated aliases; required fields must not be optional.
export const validFullBackupConfig: FullBackupConfig = {
  full_backup_max_bytes: 536870912,
  full_backup_max_uncompressed_bytes: 1073741824,
  full_backup_max_files: 10000,
  full_backup_max_compression_ratio: 100,
  orphan_upload_files: 0,
};
export const validFullBackupStatus: FullBackupStatus = {
  ready: true,
  issues: [],
  orphan_upload_files: 0,
};
// @ts-expect-error orphan_upload_files is required on FullBackupConfig
export const missingOrphanFullBackupConfig: FullBackupConfig = {
  full_backup_max_bytes: 536870912,
  full_backup_max_uncompressed_bytes: 1073741824,
  full_backup_max_files: 10000,
  full_backup_max_compression_ratio: 100,
};
// @ts-expect-error ready is required on FullBackupStatus
export const missingReadyFullBackupStatus: FullBackupStatus = {
  issues: [],
  orphan_upload_files: 0,
};

// Household invites/member administration contracts (issue #30) must stay strict:
// role unions reject arbitrary roles/null and invite acceptance requires all fields.
export const validHouseholdRole: HouseholdRole = 'owner';
export const validInviteCreate: HouseholdInviteInput = {
  email: 'member@example.com',
  role: 'member',
};
export const validInviteCreateDefault: HouseholdInviteInput = { email: 'member@example.com' };
export const validHouseholdUserUpdate: HouseholdUserUpdate = {
  role: 'owner',
  active: true,
};
// @ts-expect-error arbitrary invite role is not allowed
export const inviteCreateBadRole: HouseholdInviteInput = { email: 'a@b.co', role: 'admin' };
// @ts-expect-error invite email is required
export const inviteCreateMissingEmail: HouseholdInviteInput = { role: 'member' };
// @ts-expect-error arbitrary user role is not allowed
export const householdUserBadRole: HouseholdUserUpdate = { role: 'admin' };
// @ts-expect-error role is not nullable on household user updates
export const householdUserNullRole: HouseholdUserUpdate = { role: null };
// @ts-expect-error active is not nullable on household user updates
export const householdUserNullActive: HouseholdUserUpdate = { active: null };
// @ts-expect-error invite acceptance requires token
export const inviteAcceptMissingToken: InviteAcceptInput = {
  name: 'Member',
  password: 'LedgerVault#2026',
};
