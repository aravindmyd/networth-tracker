import { useId, type FormEvent, type ReactNode, type RefObject } from 'react';
import { fieldErrorCount, type FieldErrors } from '../formErrors';
import { ErrorNote, Sheet } from './ui';

export interface FormSheetProps {
  open: boolean;
  title: string;
  eyebrow?: ReactNode;
  intro?: ReactNode;
  onClose: () => void;
  onSubmit: (event: FormEvent<HTMLFormElement>) => void;
  busy?: boolean;
  submitLabel: string;
  busyLabel?: string;
  cancelLabel?: string;
  errorSummary?: ReactNode;
  className?: string;
  /** Fallback trigger when the active element on open is not a usable trigger. */
  returnFocusRef?: RefObject<HTMLElement | null>;
  children: ReactNode;
}

/**
 * Create/edit form container: right-side sheet on desktop (520px), full-height
 * sheet on mobile, scrollable body and a sticky footer with Save and Cancel.
 */
export function FormSheet({
  open,
  title,
  eyebrow,
  intro,
  onClose,
  onSubmit,
  busy = false,
  submitLabel,
  busyLabel,
  cancelLabel = 'Cancel',
  errorSummary,
  className,
  returnFocusRef,
  children,
}: FormSheetProps) {
  const formId = `form-sheet-${useId()}`;
  return (
    <Sheet
      open={open}
      title={title}
      eyebrow={eyebrow}
      intro={intro}
      onClose={onClose}
      busy={busy}
      variant="side"
      returnFocusRef={returnFocusRef}
      footer={
        <>
          <button type="submit" form={formId} className="btn" disabled={busy}>
            {busy ? (busyLabel ?? submitLabel) : submitLabel}
          </button>
          <button type="button" className="btn-quiet" onClick={onClose} disabled={busy}>
            {cancelLabel}
          </button>
        </>
      }
    >
      <form
        id={formId}
        className={`form edit-form form-sheet-form${className ? ` ${className}` : ''}`}
        onSubmit={onSubmit}
        noValidate
      >
        {errorSummary}
        {children}
      </form>
    </Sheet>
  );
}

/**
 * Short summary at the top of the form (role=alert). Server errors keep their
 * full message; client validation shows a compact count that links to the fields.
 */
export function FormErrorSummary<K extends string>({
  errors,
  serverError,
}: {
  errors: FieldErrors<K>;
  serverError: string | null;
}) {
  if (serverError) return <ErrorNote message={serverError} />;
  const count = fieldErrorCount(errors);
  if (count === 0) return null;
  return (
    <p className="form-error form-error-summary" role="alert">
      {count === 1
        ? 'Fix the highlighted field before saving.'
        : `Fix the ${count} highlighted fields before saving.`}
    </p>
  );
}
