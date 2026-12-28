import type { DepositSummary } from '../api';
import {
  COMPOUNDING_OPTIONS,
  MAX_ANNUAL_RATE_PCT,
  MAX_PERIODIC_RATE_DECIMALS,
  MAX_TENURE_MONTHS,
  PAYOUT_OPTIONS,
  type CompoundingFrequency,
  type DepositCategory,
  type PayoutFrequency,
} from '../deposits';
import { paiseToRupeesInput } from '../format';
import { invalidFieldProps } from '../formErrors';
import { Field } from './ui';

/** FD/RD terms + live read-only calculated values shared by Add and Edit asset forms. */
export function DepositFields({
  category,
  useTerms,
  onUseTermsChange,
  amount,
  onAmountChange,
  rate,
  onRateChange,
  startOn,
  onStartOnChange,
  tenureMonths,
  onTenureMonthsChange,
  compounding,
  onCompoundingChange,
  payout,
  onPayoutChange,
  summary,
  maturityOnPreview,
  idPrefix,
  disabled = false,
  errors,
}: {
  category: DepositCategory;
  useTerms: boolean;
  onUseTermsChange: (value: boolean) => void;
  amount: string;
  onAmountChange: (value: string) => void;
  rate: string;
  onRateChange: (value: string) => void;
  startOn: string;
  onStartOnChange: (value: string) => void;
  tenureMonths: string;
  onTenureMonthsChange: (value: string) => void;
  compounding: CompoundingFrequency;
  onCompoundingChange: (value: CompoundingFrequency) => void;
  payout: PayoutFrequency;
  onPayoutChange: (value: PayoutFrequency) => void;
  summary: DepositSummary | null;
  maturityOnPreview: string | null;
  idPrefix: string;
  disabled?: boolean;
  errors?: { amount?: string; rate?: string; start?: string; tenure?: string };
}) {
  const isFd = category === 'fd';
  const periodic = isFd && payout === 'periodic';
  const payoutValue: PayoutFrequency = isFd ? payout : 'cumulative';
  const maturityDate = summary?.maturity_on ?? maturityOnPreview ?? '';
  const currentValue = summary ? paiseToRupeesInput(summary.current_value_paise) : '';
  const maturityValue = summary ? paiseToRupeesInput(summary.maturity_value_paise) : '';

  return (
    <>
      <label className={`check deposit-toggle span-2${disabled ? ' is-disabled' : ''}`}>
        <input
          id={`${idPrefix}-use-terms`}
          type="checkbox"
          checked={useTerms}
          onChange={(event) => onUseTermsChange(event.target.checked)}
          disabled={disabled}
        />
        <span>
          <strong>{isFd ? 'Calculate from FD terms' : 'Calculate from RD terms'}</strong>
          <span className="deposit-toggle-hint">
            {' '}
            Server-computed maturity and today&apos;s accrued value. Uncheck to keep a manual
            current value (legacy mode).
          </span>
        </span>
      </label>
      {useTerms && (
        <>
          <Field
            label={isFd ? 'Deposit amount (₹)' : 'Monthly installment (₹)'}
            htmlFor={`${idPrefix}-amount`}
            hint={
              isFd
                ? 'Principal deposited. Invested value equals this amount.'
                : 'Installment due from the start date each month; invested value counts installments paid to date.'
            }
            error={errors?.amount}
          >
            <input
              id={`${idPrefix}-amount`}
              className="input fig"
              type="text"
              inputMode="decimal"
              value={amount}
              onChange={(event) => onAmountChange(event.target.value)}
              placeholder={isFd ? 'e.g. 100000' : 'e.g. 5000'}
              autoComplete="off"
              disabled={disabled}
              {...invalidFieldProps(`${idPrefix}-amount`, errors?.amount)}
            />
          </Field>
          <Field
            label="Annual interest rate (%)"
            htmlFor={`${idPrefix}-rate`}
            hint={`0–${MAX_ANNUAL_RATE_PCT}, up to ${MAX_PERIODIC_RATE_DECIMALS} decimals (e.g. 7.25).`}
            error={errors?.rate}
          >
            <input
              id={`${idPrefix}-rate`}
              className="input fig"
              type="text"
              inputMode="decimal"
              value={rate}
              onChange={(event) => onRateChange(event.target.value)}
              placeholder="e.g. 7.25"
              autoComplete="off"
              disabled={disabled}
              {...invalidFieldProps(`${idPrefix}-rate`, errors?.rate)}
            />
          </Field>
          <Field
            label="Start date"
            htmlFor={`${idPrefix}-start`}
            hint="Deposit date or first installment date. Today or earlier."
            error={errors?.start}
          >
            <input
              id={`${idPrefix}-start`}
              className="input"
              type="date"
              value={startOn}
              onChange={(event) => onStartOnChange(event.target.value)}
              disabled={disabled}
              {...invalidFieldProps(`${idPrefix}-start`, errors?.start)}
            />
          </Field>
          <Field
            label="Tenure (months)"
            htmlFor={`${idPrefix}-tenure`}
            hint={`Whole months, 1–${MAX_TENURE_MONTHS}. Maturity date is added automatically.`}
            error={errors?.tenure}
          >
            <input
              id={`${idPrefix}-tenure`}
              className="input fig"
              type="text"
              inputMode="numeric"
              value={tenureMonths}
              onChange={(event) => onTenureMonthsChange(event.target.value)}
              placeholder="e.g. 12"
              autoComplete="off"
              disabled={disabled}
              {...invalidFieldProps(`${idPrefix}-tenure`, errors?.tenure)}
            />
          </Field>
          <Field
            label="Compounding"
            htmlFor={`${idPrefix}-compounding`}
            hint={
              periodic
                ? 'Periodic payout uses simple interest; interest is paid out and excluded from the deposit value.'
                : 'Quarterly is the standard Indian FD/RD compounding frequency.'
            }
          >
            <select
              id={`${idPrefix}-compounding`}
              className="input"
              value={compounding}
              onChange={(event) =>
                onCompoundingChange(event.target.value as CompoundingFrequency)
              }
              disabled={disabled || periodic}
            >
              {COMPOUNDING_OPTIONS.map((option) => (
                <option key={option.value} value={option.value}>
                  {option.label}
                </option>
              ))}
            </select>
          </Field>
          <Field
            label="Payout"
            htmlFor={`${idPrefix}-payout`}
            hint={
              isFd
                ? 'Cumulative compounds until maturity; periodic pays interest out periodically.'
                : 'RD interest is compounded and paid at maturity.'
            }
          >
            <select
              id={`${idPrefix}-payout`}
              className="input"
              value={payoutValue}
              onChange={(event) => onPayoutChange(event.target.value as PayoutFrequency)}
              disabled={disabled || !isFd}
            >
              {PAYOUT_OPTIONS.map((option) => (
                <option
                  key={option.value}
                  value={option.value}
                  disabled={!isFd && option.value === 'periodic'}
                >
                  {option.label}
                </option>
              ))}
            </select>
          </Field>
          <Field
            label="Maturity date"
            htmlFor={`${idPrefix}-maturity`}
            hint="Start date plus tenure (calendar months, clamped to month end)."
          >
            <input
              id={`${idPrefix}-maturity`}
              className="input fig"
              type="text"
              value={maturityDate}
              readOnly
              aria-readonly={true}
              placeholder="Calculated"
              disabled={disabled}
            />
          </Field>
          <Field
            label="Current value (₹)"
            htmlFor={`${idPrefix}-computed-current`}
            hint="Accrued value as of today (Asia/Kolkata), capped at maturity value."
          >
            <input
              id={`${idPrefix}-computed-current`}
              className="input fig"
              type="text"
              value={currentValue}
              readOnly
              aria-readonly={true}
              placeholder="Calculated"
              disabled={disabled}
            />
          </Field>
          <Field
            label="Maturity value (₹)"
            htmlFor={`${idPrefix}-maturity-value`}
            hint={
              periodic
                ? 'Maturity payout equals principal; total interest is shown in the preview below.'
                : 'Principal plus compounded interest at maturity.'
            }
          >
            <input
              id={`${idPrefix}-maturity-value`}
              className="input fig"
              type="text"
              value={maturityValue}
              readOnly
              aria-readonly={true}
              placeholder="Calculated"
              disabled={disabled}
            />
          </Field>
        </>
      )}
    </>
  );
}
