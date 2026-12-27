import { invalidFieldProps } from '../formErrors';
import { purityOptions } from '../labels';
import { Field } from './ui';

/** Weight + purity inputs shared by the add/edit asset forms for gold and silver. */
export function MetalFields({
  category,
  grams,
  onGramsChange,
  purity,
  onPurityChange,
  idPrefix,
  gramsReadOnly = false,
  gramsHint,
  errors,
}: {
  category: string;
  grams: string;
  onGramsChange: (value: string) => void;
  purity: string;
  onPurityChange: (value: string) => void;
  idPrefix: string;
  gramsReadOnly?: boolean;
  gramsHint?: string;
  errors?: { grams?: string; purity?: string };
}) {
  return (
    <>
      <Field
        label="Weight (grams)"
        htmlFor={`${idPrefix}-grams`}
        hint={gramsHint}
        error={errors?.grams}
      >
        <input
          id={`${idPrefix}-grams`}
          className="input fig"
          type="text"
          inputMode="decimal"
          value={grams}
          onChange={(event) => onGramsChange(event.target.value)}
          placeholder="e.g. 10"
          autoComplete="off"
          disabled={gramsReadOnly}
          {...invalidFieldProps(`${idPrefix}-grams`, errors?.grams)}
        />
      </Field>
      <Field label="Purity" htmlFor={`${idPrefix}-purity`} error={errors?.purity}>
        <select
          id={`${idPrefix}-purity`}
          className="input"
          value={purity}
          onChange={(event) => onPurityChange(event.target.value)}
          {...invalidFieldProps(`${idPrefix}-purity`, errors?.purity)}
        >
          {purityOptions(category).map((option) => (
            <option key={option.value} value={option.value}>
              {option.label}
            </option>
          ))}
        </select>
      </Field>
    </>
  );
}
