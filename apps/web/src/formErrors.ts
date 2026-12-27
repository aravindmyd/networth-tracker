export type FieldErrors<K extends string = string> = Partial<Record<K, string>>;

/** First field with an error, following the visible field order. */
export function firstInvalidField<K extends string>(
  errors: FieldErrors<K>,
  order: readonly K[],
): K | null {
  for (const field of order) {
    if (errors[field]) return field;
  }
  return null;
}

export function hasFieldErrors<K extends string>(errors: FieldErrors<K>): boolean {
  return Object.values(errors).some((message) => typeof message === 'string' && message.length > 0);
}

/** Number of fields with an error, used for the short summary at the top of a form sheet. */
export function fieldErrorCount<K extends string>(errors: FieldErrors<K>): number {
  return Object.values(errors).filter(
    (message) => typeof message === 'string' && message.length > 0,
  ).length;
}

/** ARIA attributes tying a control to the inline error rendered by Field. */
export function invalidFieldProps(
  fieldId: string,
  error: string | null | undefined,
): { 'aria-invalid'?: true; 'aria-describedby'?: string } {
  if (!error) return {};
  return {
    'aria-invalid': true,
    'aria-describedby': `${fieldId}-error`,
  };
}

export function fieldErrorId(fieldId: string): string {
  return `${fieldId}-error`;
}

/**
 * Move focus to the first invalid control. Returns the focused field key so callers can
 * decide whether to expand a collapsed optional section first.
 */
export function focusInvalidField<K extends string>(
  errors: FieldErrors<K>,
  order: readonly K[],
  ids: Record<K, string>,
): K | null {
  const field = firstInvalidField(errors, order);
  if (!field) return null;
  if (typeof document !== 'undefined') {
    const element = document.getElementById(ids[field]);
    if (element && typeof (element as HTMLElement).focus === 'function') {
      (element as HTMLElement).focus();
      if (typeof (element as HTMLElement).scrollIntoView === 'function') {
        (element as HTMLElement).scrollIntoView({ block: 'nearest', inline: 'nearest' });
      }
    }
  }
  return field;
}
