import { useEffect, useMemo, useRef, useState, type KeyboardEvent, type ReactNode } from 'react';
import { useNavigate } from 'react-router-dom';
import { api, type Asset, type Loan, type Policy } from '../api';
import { useApi } from '../useApi';
import { formatInr } from '../format';
import { categoryLabel, loanTypeLabel, policyCategoryLabel } from '../labels';
import { isTopModal, pushModal, removeModal } from '../modalStack';
import {
  prioritizeSearchResults,
  readRecentSearches,
  recordRecentSearch,
  searchShortcutLabel,
  type RecentSearchItem,
  type RecentSearchKind,
} from '../searchPalette';
import {
  IconAssets,
  IconAnalytics,
  IconBell,
  IconBusiness,
  IconDashboard,
  IconHistory,
  IconInsurance,
  IconLoans,
  IconSearch,
  IconSettings,
} from './icons';

interface SearchData {
  assets: Asset[];
  loans: Loan[];
  policies: Policy[];
}

interface ResultItem {
  key: string;
  group: string;
  title: string;
  meta: string;
  to: string;
  kind: RecentSearchKind;
  icon: ReactNode;
}

function iconForKind(kind: RecentSearchKind, key?: string): ReactNode {
  if (kind === 'business') return <IconBusiness size={17} />;
  if (kind === 'asset') return <IconAssets size={17} />;
  if (kind === 'loan') return <IconLoans size={17} />;
  if (kind === 'policy') return <IconInsurance size={17} />;
  switch (key) {
    case 'page-dashboard':
      return <IconDashboard size={17} />;
    case 'page-analytics':
      return <IconAnalytics size={17} />;
    case 'page-assets':
      return <IconAssets size={17} />;
    case 'page-loans':
      return <IconLoans size={17} />;
    case 'page-insurance':
      return <IconInsurance size={17} />;
    case 'page-businesses':
      return <IconBusiness size={17} />;
    case 'page-history':
      return <IconHistory size={17} />;
    case 'page-notifications':
      return <IconBell size={17} />;
    case 'page-settings':
      return <IconSettings size={17} />;
    default:
      return <IconDashboard size={17} />;
  }
}

const QUICK_JUMP_KEYS = new Set([
  'page-dashboard',
  'page-assets',
  'page-loans',
  'page-insurance',
  'page-businesses',
  'page-settings',
]);

export function SearchPalette({
  open,
  onClose,
}: {
  open: boolean;
  onClose: () => void;
}) {
  const navigate = useNavigate();
  const inputRef = useRef<HTMLInputElement>(null);
  const panelRef = useRef<HTMLDivElement>(null);
  const listboxRef = useRef<HTMLDivElement>(null);
  const modalTokenRef = useRef<symbol | null>(null);
  const previousFocusRef = useRef<HTMLElement | null>(null);
  const [query, setQuery] = useState('');
  const [active, setActive] = useState(0);
  const [recentItems, setRecentItems] = useState<RecentSearchItem[]>(() => readRecentSearches());
  const shortcutHint = useMemo(() => searchShortcutLabel(), []);
  const { data, loading, error } = useApi<SearchData>(
    async () => {
      const [assets, loans, policies] = await Promise.all([
        api.listAssets('active'),
        api.listLoans('all'),
        api.listPolicies('all'),
      ]);
      return { assets, loans, policies };
    },
    [open],
  );

  useEffect(() => {
    if (!open) return;
    const modalToken = pushModal();
    modalTokenRef.current = modalToken;
    previousFocusRef.current =
      document.activeElement instanceof HTMLElement ? document.activeElement : null;
    setQuery('');
    setActive(0);
    setRecentItems(readRecentSearches());
    const previous = document.body.style.overflow;
    document.body.style.overflow = 'hidden';
    const focusFrame = window.requestAnimationFrame(() => inputRef.current?.focus());
    return () => {
      removeModal(modalToken);
      if (modalTokenRef.current === modalToken) modalTokenRef.current = null;
      window.cancelAnimationFrame(focusFrame);
      document.body.style.overflow = previous;
      const previousFocus = previousFocusRef.current;
      if (previousFocus && previousFocus.isConnected) {
        previousFocus.focus({ preventScroll: true });
      } else {
        const fallback = Array.from(
          document.querySelectorAll<HTMLElement>('.topbar-search, .mnav-add-btn, .mnav-more'),
        ).find((element) => element.getClientRects().length > 0);
        fallback?.focus({ preventScroll: true });
      }
      previousFocusRef.current = null;
    };
  }, [open]);

  const results = useMemo<ResultItem[]>(() => {
    const q = query.trim().toLowerCase();

    const allPages: ResultItem[] = [
      { key: 'page-dashboard', group: 'Pages', title: 'Dashboard', meta: 'Net worth and activity', to: '/', kind: 'page', icon: <IconDashboard size={17} /> },
      { key: 'page-analytics', group: 'Pages', title: 'Analytics', meta: 'Cashflow, runway and prepayment charts', to: '/analytics', kind: 'page', icon: <IconAnalytics size={17} /> },
      { key: 'page-assets', group: 'Pages', title: 'Assets', meta: 'Search and filter assets', to: '/assets', kind: 'page', icon: <IconAssets size={17} /> },
      { key: 'page-loans', group: 'Pages', title: 'Loans', meta: 'EMIs and payments', to: '/loans', kind: 'page', icon: <IconLoans size={17} /> },
      { key: 'page-insurance', group: 'Pages', title: 'Insurance', meta: 'Policies and renewals', to: '/insurance', kind: 'page', icon: <IconInsurance size={17} /> },
      { key: 'page-businesses', group: 'Pages', title: 'Businesses', meta: 'Capital accounts and profit', to: '/businesses', kind: 'page', icon: <IconBusiness size={17} /> },
      { key: 'page-history', group: 'Pages', title: 'History', meta: 'Monthly snapshots and activity', to: '/history', kind: 'page', icon: <IconHistory size={17} /> },
      { key: 'page-notifications', group: 'Pages', title: 'Notifications', meta: 'Persisted daily reminder alerts', to: '/notifications', kind: 'page', icon: <IconBell size={17} /> },
      { key: 'page-settings', group: 'Pages', title: 'Settings', meta: 'Family, income and preferences', to: '/settings', kind: 'page', icon: <IconSettings size={17} /> },
    ];

    if (!q) {
      const recents: ResultItem[] = recentItems.map((entry) => ({
        key: `recent-${entry.key}`,
        group: 'Recent',
        title: entry.label,
        meta: entry.sub,
        to: entry.href,
        kind: entry.kind,
        icon: iconForKind(entry.kind, entry.key),
      }));
      const quickJump: ResultItem[] = allPages
        .filter((page) => QUICK_JUMP_KEYS.has(page.key))
        .map((page) => ({ ...page, group: 'Quick jump' }));
      return [...recents, ...quickJump];
    }

    if (!data) return [];
    const match = (...values: Array<string | null | undefined>) =>
      values.some((value) => (value ?? '').toLowerCase().includes(q));

    const pages = allPages.filter((item) => match(item.title, item.meta));

    const assets: ResultItem[] = data.assets
      .filter((asset) => asset.category !== 'business' && match(asset.name, categoryLabel(asset.category)))
      .map((asset) => ({
        key: `asset-${asset.id}`,
        group: 'Assets',
        title: asset.name,
        meta: `${categoryLabel(asset.category)} · ${formatInr(asset.current_value_paise)}`,
        to: `/assets/${asset.id}`,
        kind: 'asset',
        icon: <IconAssets size={17} />,
      }));

    const businesses: ResultItem[] = data.assets
      .filter((asset) => asset.category === 'business' && match(asset.name, categoryLabel(asset.category), asset.notes))
      .map((asset) => ({
        key: `business-${asset.id}`,
        group: 'Businesses',
        title: asset.name,
        meta: `Business · ${formatInr(asset.current_value_paise)}`,
        to: `/businesses/${asset.id}`,
        kind: 'business',
        icon: <IconBusiness size={17} />,
      }));

    const loans: ResultItem[] = data.loans
      .filter((loan) => match(loan.name, loan.lender, loanTypeLabel(loan.type)))
      .map((loan) => ({
        key: `loan-${loan.id}`,
        group: 'Loans',
        title: loan.name,
        meta: `${loanTypeLabel(loan.type)}${loan.lender ? ` · ${loan.lender}` : ''} · ${formatInr(loan.remaining_total_paise)}`,
        to: `/loans/${loan.id}`,
        kind: 'loan',
        icon: <IconLoans size={17} />,
      }));

    const policies: ResultItem[] = data.policies
      .filter((policy) => match(policy.name, policy.insurer, policy.policy_no, policyCategoryLabel(policy.category)))
      .map((policy) => ({
        key: `policy-${policy.id}`,
        group: 'Insurance',
        title: policy.name,
        meta: `${policy.insurer ?? 'Insurance'} · ${formatInr(policy.premium_paise)}`,
        to: '/insurance',
        kind: 'policy',
        icon: <IconInsurance size={17} />,
      }));

    return prioritizeSearchResults({ pages, assets, businesses, loans, policies }, query);
  }, [data, query, recentItems]);

  useEffect(() => {
    setActive(0);
  }, [query]);

  useEffect(() => {
    const activeOption = listboxRef.current?.querySelector<HTMLElement>(
      '[role="option"][aria-selected="true"]',
    );
    activeOption?.scrollIntoView?.({ block: 'nearest' });
  }, [active, results]);

  if (!open) return null;

  function go(item: ResultItem | undefined) {
    if (!item) return;
    const storageKey =
      item.group === 'Recent' && item.key.startsWith('recent-')
        ? item.key.slice('recent-'.length)
        : item.key;
    recordRecentSearch({
      key: storageKey,
      label: item.title,
      sub: item.meta,
      href: item.to,
      kind: item.kind,
    });
    onClose();
    navigate(item.to);
  }

  function handlePanelKeyDown(event: KeyboardEvent<HTMLDivElement>) {
    const modalToken = modalTokenRef.current;
    if (modalToken && !isTopModal(modalToken)) return;
    if (event.key === 'Escape') {
      event.preventDefault();
      event.stopPropagation();
      onClose();
      return;
    }
    if (event.key !== 'Tab') return;
    const panel = panelRef.current;
    if (!panel) return;
    const items = Array.from(
      panel.querySelectorAll<HTMLElement>(
        'input:not([disabled]):not([tabindex="-1"]), button:not([disabled]):not([tabindex="-1"]), a[href]:not([tabindex="-1"]), [tabindex]:not([tabindex="-1"])',
      ),
    ).filter((element) => element.getClientRects().length > 0);
    if (items.length === 0) return;
    const first = items[0];
    const last = items[items.length - 1];
    const active = document.activeElement;
    if (event.shiftKey) {
      if (active === first || !panel.contains(active)) {
        event.preventDefault();
        last.focus();
      }
    } else if (active === last || !panel.contains(active)) {
      event.preventDefault();
      first.focus();
    }
  }

  function handleKeyDown(event: KeyboardEvent<HTMLInputElement>) {
    if (event.key === 'ArrowDown') {
      event.preventDefault();
      setActive((index) => Math.min(index + 1, Math.max(results.length - 1, 0)));
    } else if (event.key === 'ArrowUp') {
      event.preventDefault();
      setActive((index) => Math.max(index - 1, 0));
    } else if (event.key === 'Enter') {
      event.preventDefault();
      go(results[active]);
    }
  }

  let lastGroup = '';
  const activeOptionId =
    results[active] !== undefined ? `search-option-${results[active].key}` : undefined;

  return (
    <div className="command-backdrop" onMouseDown={onClose}>
      <div
        ref={panelRef}
        className="command-panel"
        role="dialog"
        aria-modal="true"
        aria-label="Search Wealth Tracker"
        onMouseDown={(event) => event.stopPropagation()}
        onKeyDown={handlePanelKeyDown}
      >
        <div className="command-input-row">
          <IconSearch size={18} />
          <input
            ref={inputRef}
            type="search"
            role="combobox"
            aria-expanded="true"
            aria-controls="search-results"
            aria-autocomplete="list"
            aria-activedescendant={activeOptionId}
            value={query}
            onChange={(event) => setQuery(event.target.value)}
            onKeyDown={handleKeyDown}
            placeholder="Search assets, businesses, loans, policies or pages…"
            aria-label="Search"
            autoComplete="off"
          />
          <kbd>Esc</kbd>
        </div>
        <div
          ref={listboxRef}
          id="search-results"
          className="command-results"
          role="listbox"
          aria-label="Search results"
        >
          {loading && !data && query.trim().length > 0 && (
            <p className="command-state muted">Searching your ledger…</p>
          )}
          {error && query.trim().length > 0 && <p className="command-state field-error">{error}</p>}
          {data && query.trim().length > 0 && results.length === 0 && (
            <p className="command-state muted">No matches for “{query.trim()}”.</p>
          )}
          {results.map((item, index) => {
            const showGroup = item.group !== lastGroup;
            lastGroup = item.group;
            return (
              <div key={item.key} role="presentation">
                {showGroup && (
                  <div className="command-group" role="presentation">
                    {item.group}
                  </div>
                )}
                <button
                  type="button"
                  role="option"
                  id={`search-option-${item.key}`}
                  aria-selected={index === active}
                  tabIndex={-1}
                  className={`command-item${index === active ? ' is-active' : ''}`}
                  onMouseEnter={() => setActive(index)}
                  onClick={() => go(item)}
                >
                  <span className="command-item-icon" aria-hidden="true">
                    {item.icon}
                  </span>
                  <span className="command-item-text">
                    <span className="command-item-title">{item.title}</span>
                    <span className="command-item-meta">{item.meta}</span>
                  </span>
                </button>
              </div>
            );
          })}
        </div>
        <div className="command-footer" aria-hidden="true">
          <span>
            <kbd>↑↓</kbd> Navigate
          </span>
          <span>
            <kbd>Enter</kbd> Open
          </span>
          <span>
            <kbd>{shortcutHint}</kbd> Toggle
          </span>
        </div>
      </div>
    </div>
  );
}
