import { useCallback, useEffect, useState } from 'react';
import {
  CASHFLOW_BASIS_EVENT,
  CASHFLOW_BASIS_STORAGE_KEY,
  DEFAULT_CASHFLOW_BASIS,
  isDefaultCashflowBasis,
  loadCashflowBasis,
  parseCashflowBasis,
  saveCashflowBasis,
  type CashflowBasis,
} from './analytics';

export interface UseCashflowBasisResult {
  basis: CashflowBasis;
  setBasis: (next: CashflowBasis | ((prev: CashflowBasis) => CashflowBasis)) => void;
  resetBasis: () => void;
  isDefault: boolean;
}

/**
 * React hook keeping CashflowBasis synchronized across mounted components on the
 * same page (via custom window event) and across browser tabs (via storage event).
 */
export function useCashflowBasis(): UseCashflowBasisResult {
  const [basis, setBasisState] = useState<CashflowBasis>(() => loadCashflowBasis());

  useEffect(() => {
    if (typeof window === 'undefined') return;

    const handleCustomEvent = (event: Event) => {
      const detail = (event as CustomEvent<CashflowBasis>).detail;
      const next = parseCashflowBasis(detail);
      setBasisState((prev) =>
        prev.includeLoans === next.includeLoans &&
        prev.includeInsurance === next.includeInsurance &&
        prev.includeInvestments === next.includeInvestments
          ? prev
          : next,
      );
    };

    const handleStorageEvent = (event: StorageEvent) => {
      if (event.key !== CASHFLOW_BASIS_STORAGE_KEY) return;
      const next = parseCashflowBasis(event.newValue);
      setBasisState(next);
    };

    window.addEventListener(CASHFLOW_BASIS_EVENT, handleCustomEvent);
    window.addEventListener('storage', handleStorageEvent);
    return () => {
      window.removeEventListener(CASHFLOW_BASIS_EVENT, handleCustomEvent);
      window.removeEventListener('storage', handleStorageEvent);
    };
  }, []);

  const setBasis = useCallback(
    (next: CashflowBasis | ((prev: CashflowBasis) => CashflowBasis)) => {
      setBasisState((prev) => {
        const resolved = typeof next === 'function' ? next(prev) : next;
        saveCashflowBasis(resolved);
        if (typeof window !== 'undefined') {
          window.dispatchEvent(
            new CustomEvent<CashflowBasis>(CASHFLOW_BASIS_EVENT, { detail: resolved }),
          );
        }
        return resolved;
      });
    },
    [],
  );

  const resetBasis = useCallback(() => {
    setBasis({ ...DEFAULT_CASHFLOW_BASIS });
  }, [setBasis]);

  return {
    basis,
    setBasis,
    resetBasis,
    isDefault: isDefaultCashflowBasis(basis),
  };
}
