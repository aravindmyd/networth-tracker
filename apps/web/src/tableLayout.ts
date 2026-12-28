export type TableColumnAlign = 'text' | 'num' | 'actions';

/** Shared alignment classes for data-table headers and their body cells. */
export function tableColumnClass(align: TableColumnAlign): string {
  if (align === 'num') return 'num';
  if (align === 'actions') return 'cell-action';
  return '';
}

export const XIRR_HEADER_LABEL = 'Return (XIRR)';
export const XIRR_HEADER_TITLE = 'Annualised return (XIRR)';

export interface RowMenuActionLike {
  label: string;
  danger?: boolean;
}

/** Keep destructive row actions last while preserving the order of all other actions. */
export function orderRowMenuActions<T extends RowMenuActionLike>(actions: readonly T[]): T[] {
  return [
    ...actions.filter((action) => !action.danger),
    ...actions.filter((action) => action.danger),
  ];
}
