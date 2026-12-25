import {
  createContext,
  useCallback,
  useContext,
  useEffect,
  useMemo,
  useState,
  type ReactNode,
} from 'react';
import { api, type CustomView, type Owner } from './api';
import { useAuth } from './auth';

interface OwnerFilterValue {
  /** Selected family member name, or null for the whole household or a custom view. */
  owner: string | null;
  /** Selected custom view (saved group of members), or null. */
  view: CustomView | null;
  /** Selected custom view id, or null (only set once the view is loaded). */
  viewId: number | null;
  /** Display name of the current filter: Household, member name or view name. */
  label: string;
  /** Default owner for new records: selected member or single-member view. */
  defaultOwnerName: string;
  setOwner: (owner: string | null) => void;
  setView: (viewId: number | null) => void;
  owners: Owner[];
  views: CustomView[];
  ownersLoading: boolean;
  viewsLoading: boolean;
}

const OwnerFilterContext = createContext<OwnerFilterValue | null>(null);
const HOUSEHOLD_STORAGE = '__household';
const VIEW_PREFIX = 'view:';

function readStored(key: string): string | null {
  try {
    const stored = window.localStorage.getItem(key);
    if (!stored || stored === HOUSEHOLD_STORAGE) return null;
    return stored;
  } catch {
    return null;
  }
}

function removeStored(key: string) {
  try {
    window.localStorage.removeItem(key);
  } catch {
    // ignore storage errors
  }
}

/**
 * Global member/view filter shared by the Dashboard, Assets, Loans and Insurance pages.
 * Stores either a member name, `view:<id>` for a saved custom view, or nothing for Household.
 * Persisted per household in localStorage; falls back to Household if a member or view is
 * deactivated/removed.
 */
export function OwnerFilterProvider({ children }: { children: ReactNode }) {
  const { user } = useAuth();
  const storageKey = `wt.ownerFilter.${user?.household_id ?? 'none'}`;
  const [selection, setSelection] = useState<string | null>(() => readStored(storageKey));
  const [owners, setOwners] = useState<Owner[]>([]);
  const [ownersLoading, setOwnersLoading] = useState(true);
  const [views, setViews] = useState<CustomView[]>([]);
  const [viewsLoading, setViewsLoading] = useState(true);

  useEffect(() => {
    setSelection(readStored(storageKey));
  }, [storageKey]);

  const reloadOwners = useCallback(async () => {
    try {
      setOwners(await api.listOwners());
    } catch {
      // 401 is handled globally; other errors leave the previous list in place.
    } finally {
      setOwnersLoading(false);
    }
  }, []);

  const reloadViews = useCallback(async () => {
    try {
      setViews(await api.listViews());
    } catch {
      // 401 is handled globally; other errors leave the previous list in place.
    } finally {
      setViewsLoading(false);
    }
  }, []);

  useEffect(() => {
    void reloadOwners();
    void reloadViews();
    const onOwners = () => {
      void reloadOwners();
    };
    const onViews = () => {
      void reloadViews();
    };
    window.addEventListener('wt:owners-changed', onOwners);
    window.addEventListener('wt:views-changed', onViews);
    return () => {
      window.removeEventListener('wt:owners-changed', onOwners);
      window.removeEventListener('wt:views-changed', onViews);
    };
  }, [reloadOwners, reloadViews]);

  const selectedViewId = selection?.startsWith(VIEW_PREFIX)
    ? Number(selection.slice(VIEW_PREFIX.length))
    : null;

  // If the selected member is deactivated or removed, fall back to Household.
  useEffect(() => {
    if (ownersLoading || !selection || selectedViewId !== null) return;
    if (!owners.some((item) => item.active && item.name === selection)) {
      setSelection(null);
      removeStored(storageKey);
    }
  }, [owners, ownersLoading, selection, selectedViewId, storageKey]);

  // If the selected custom view was removed, fall back to Household.
  useEffect(() => {
    if (viewsLoading || selectedViewId === null) return;
    if (!views.some((item) => item.id === selectedViewId)) {
      setSelection(null);
      removeStored(storageKey);
    }
  }, [selectedViewId, storageKey, views, viewsLoading]);

  const setOwner = useCallback(
    (next: string | null) => {
      const value = next && next.trim() ? next : null;
      setSelection(value);
      try {
        if (value) window.localStorage.setItem(storageKey, value);
        else window.localStorage.removeItem(storageKey);
      } catch {
        // ignore storage errors
      }
    },
    [storageKey],
  );

  const setView = useCallback(
    (nextViewId: number | null) => {
      const value = nextViewId === null ? null : `${VIEW_PREFIX}${nextViewId}`;
      setSelection(value);
      try {
        if (value) window.localStorage.setItem(storageKey, value);
        else window.localStorage.removeItem(storageKey);
      } catch {
        // ignore storage errors
      }
    },
    [storageKey],
  );

  const view =
    selectedViewId !== null ? (views.find((item) => item.id === selectedViewId) ?? null) : null;
  const owner = selection && selectedViewId === null ? selection : null;
  const viewId = view?.id ?? null;
  const label = view ? view.name : (owner ?? 'Household');
  const defaultOwnerName =
    owner ?? (view && view.members.length === 1 ? view.members[0] : '');

  const value = useMemo(
    () => ({
      owner,
      view,
      viewId,
      label,
      defaultOwnerName,
      setOwner,
      setView,
      owners,
      views,
      ownersLoading,
      viewsLoading,
    }),
    [
      owner,
      view,
      viewId,
      label,
      defaultOwnerName,
      setOwner,
      setView,
      owners,
      views,
      ownersLoading,
      viewsLoading,
    ],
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
