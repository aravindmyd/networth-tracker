import { invalidFieldProps } from '../formErrors';
import {
  JEWELLERY_DEFAULT_QUALITY,
  JEWELLERY_METAL_TYPES,
  jewelleryQualities,
} from '../labels';
import { Field } from './ui';

/** Metal type, quality (dependent on metal) and net weight for jewellery items. */
export function JewelleryFields({
  metalType,
  onMetalTypeChange,
  quality,
  onQualityChange,
  weight,
  onWeightChange,
  idPrefix,
  errors,
}: {
  metalType: string;
  onMetalTypeChange: (value: string) => void;
  quality: string;
  onQualityChange: (value: string) => void;
  weight: string;
  onWeightChange: (value: string) => void;
  idPrefix: string;
  errors?: { weight?: string; quality?: string };
}) {
  const options = jewelleryQualities(metalType);
  return (
    <>
      <Field label="Metal type" htmlFor={`${idPrefix}-metal-type`}>
        <select
          id={`${idPrefix}-metal-type`}
          className="input"
          value={metalType}
          onChange={(event) => {
            const next = event.target.value;
            onMetalTypeChange(next);
            onQualityChange(JEWELLERY_DEFAULT_QUALITY[next] ?? '');
          }}
        >
          {JEWELLERY_METAL_TYPES.map((option) => (
            <option key={option.value} value={option.value}>
              {option.label}
            </option>
          ))}
        </select>
      </Field>
      <Field
        label="Quality"
        htmlFor={`${idPrefix}-quality`}
        hint="Options depend on the selected metal."
        error={errors?.quality}
      >
        <select
          id={`${idPrefix}-quality`}
          className="input"
          value={quality}
          onChange={(event) => onQualityChange(event.target.value)}
          {...invalidFieldProps(`${idPrefix}-quality`, errors?.quality)}
        >
          {options.map((option) => (
            <option key={option.value} value={option.value}>
              {option.label}
            </option>
          ))}
        </select>
      </Field>
      <Field
        label="Weight (gms)"
        htmlFor={`${idPrefix}-weight`}
        hint="Net precious-metal weight excluding stones and other materials."
        error={errors?.weight}
      >
        <input
          id={`${idPrefix}-weight`}
          className="input fig"
          type="text"
          inputMode="decimal"
          value={weight}
          onChange={(event) => onWeightChange(event.target.value)}
          placeholder="e.g. 10"
          autoComplete="off"
          {...invalidFieldProps(`${idPrefix}-weight`, errors?.weight)}
        />
      </Field>
    </>
  );
}
