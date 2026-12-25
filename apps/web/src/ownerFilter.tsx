import {
  createContext,
  useCallback,
  useContext,
  useEffect,
  useMemo,
  useState,
  type ReactNode,
} from 'react';
import { api, type Owner } from './api';
import { useAuth } from './auth';

interface OwnerFilterValue {
  /** Selected family member name, or null for the whole household. */
  owner: string | null;
  setOwner: (owner: string | null) => void;
  owners: Owner[];
  ownersLoading: boolean;
}

const OwnerFilterContext = createContext<OwnerFilterValue | null>(null);
const HOUSEHOLD_STORAGE = '__household';

/**
 * Global member filter shared by the Dashboard, Assets, Loans and Insurance pages.
 * Persisted per household in localStorage; falls back to Household if a member is deactivated.
 */
export function OwnerFilterProvider({ children }: { children: ReactNode }) {
  const { user } = useAuth();
  const storageKey = `wt.ownerFilter.${user?.household_id ?? 'none'}`;
  const [owner, setOwnerState] = useState<string | null>(() => {
    try {
      const stored = window.localStorage.getItem(storageKey);
      return stored && stored !== HOUSEHOLD_STORAGE ? stored : null;
    } catch {
      return null;
    }
  });
  const [owners, setOwners] = useState<Owner[]>([]);
  const [ownersLoading, setOwnersLoading] = useState(true);

  useEffect(() => {
    try {
      const stored = window.localStorage.getItem(storageKey);
      setOwnerState(stored && stored !== HOUSEHOLD_STORAGE ? stored : null);
    } catch {
      setOwnerState(null);
    }
  }, [storageKey]);

  const reloadOwners = useCallback(async () => {
    try {
      const list = await api.listOwners();
      setOwners(list);
    } catch {
      // 401 is handled globally; other errors leave the previous list in place.
    } finally {
      setOwnersLoading(false);
    }
  }, []);

  useEffect(() => {
    void reloadOwners();
    const onChange = () => {
      void reloadOwners();
    };
    window.addEventListener('wt:owners-changed', onChange);
    return () => window.removeEventListener('wt:owners-changed', onChange);
  }, [reloadOwners]);

  // If the selected member is deactivated or removed, fall back to the household view.
  useEffect(() => {
    if (ownersLoading || !owner) return;
    if (!owners.some((item) => item.active && item.name === owner)) {
      setOwnerState(null);
      try {
        window.localStorage.removeItem(storageKey);
      } catch {
        // ignore storage errors
      }
    }
  }, [owner, owners, ownersLoading, storageKey]);

  const setOwner = useCallback(
    (next: string | null) => {
      setOwnerState(next);
      try {
        if (next) window.localStorage.setItem(storageKey, next);
        else window.localStorage.removeItem(storageKey);
      } catch {
        // ignore storage errors
      }
    },
    [storageKey],
  );

  const value = useMemo(
    () => ({ owner, setOwner, owners, ownersLoading }),
    [owner, setOwner, owners, ownersLoading],
  );

  return <OwnerFilterContext.Provider value={value}>{children}</OwnerFilterContext.Provider>;
}

export function useOwnerFilter(): OwnerFilterValue {
  const context = useContext(OwnerFilterContext);
  if (!context) {
    throw new Error('useOwnerFilter must be used inside OwnerFilterProvider');
  }
  return context;
}
