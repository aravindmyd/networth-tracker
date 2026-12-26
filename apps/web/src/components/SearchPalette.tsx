import { useEffect, useMemo, useRef, useState, type KeyboardEvent, type ReactNode } from 'react';
import { useNavigate } from 'react-router-dom';
import { api, type Asset, type Loan, type Policy } from '../api';
import { useApi } from '../useApi';
import { formatInr } from '../format';
import { categoryLabel, loanTypeLabel, policyCategoryLabel } from '../labels';
import {
  IconAssets,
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
  icon: ReactNode;
}

export function SearchPalette({
  open,
  onClose,
}: {
  open: boolean;
  onClose: () => void;
}) {
  const navigate = useNavigate();
  const inputRef = useRef<HTMLInputElement>(null);
  const [query, setQuery] = useState('');
  const [active, setActive] = useState(0);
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
    setQuery('');
    setActive(0);
    const previous = document.body.style.overflow;
    document.body.style.overflow = 'hidden';
    window.setTimeout(() => inputRef.current?.focus(), 0);
    return () => {
      document.body.style.overflow = previous;
    };
  }, [open]);

  const results = useMemo<ResultItem[]>(() => {
    const q = query.trim().toLowerCase();
    if (!data) return [];
    const match = (...values: Array<string | null | undefined>) =>
      !q || values.some((value) => (value ?? '').toLowerCase().includes(q));

    const pages: ResultItem[] = [
      { key: 'page-dashboard', group: 'Pages', title: 'Dashboard', meta: 'Net worth and activity', to: '/', icon: <IconDashboard size={17} /> },
      { key: 'page-assets', group: 'Pages', title: 'Assets', meta: 'Search and filter assets', to: '/assets', icon: <IconAssets size={17} /> },
      { key: 'page-loans', group: 'Pages', title: 'Loans', meta: 'EMIs and payments', to: '/loans', icon: <IconLoans size={17} /> },
      { key: 'page-insurance', group: 'Pages', title: 'Insurance', meta: 'Policies and renewals', to: '/insurance', icon: <IconInsurance size={17} /> },
      { key: 'page-businesses', group: 'Pages', title: 'Businesses', meta: 'Capital accounts and profit', to: '/businesses', icon: <IconBusiness size={17} /> },
      { key: 'page-history', group: 'Pages', title: 'History', meta: 'Monthly snapshots and activity', to: '/history', icon: <IconHistory size={17} /> },
      { key: 'page-notifications', group: 'Pages', title: 'Notifications', meta: 'Persisted daily reminder alerts', to: '/notifications', icon: <IconBell size={17} /> },
      { key: 'page-settings', group: 'Pages', title: 'Settings', meta: 'Family, income and preferences', to: '/settings', icon: <IconSettings size={17} /> },
    ].filter((item) => match(item.title, item.meta));

    const assets: ResultItem[] = data.assets
      .filter((asset) => match(asset.name, categoryLabel(asset.category)))
      .map((asset) => ({
        key: `asset-${asset.id}`,
        group: 'Assets',
        title: asset.name,
        meta: `${categoryLabel(asset.category)} · ${formatInr(asset.current_value_paise)}`,
        to: asset.category === 'business' ? `/businesses/${asset.id}` : `/assets/${asset.id}`,
        icon: asset.category === 'business' ? <IconBusiness size={17} /> : <IconAssets size={17} />,
      }));

    const loans: ResultItem[] = data.loans
      .filter((loan) => match(loan.name, loan.lender, loanTypeLabel(loan.type)))
      .map((loan) => ({
        key: `loan-${loan.id}`,
        group: 'Loans',
        title: loan.name,
        meta: `${loanTypeLabel(loan.type)}${loan.lender ? ` · ${loan.lender}` : ''} · ${formatInr(loan.remaining_total_paise)}`,
        to: `/loans/${loan.id}`,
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
        icon: <IconInsurance size={17} />,
      }));

    return [...pages, ...assets, ...loans, ...policies].slice(0, 16);
  }, [data, query]);

  useEffect(() => {
    setActive(0);
  }, [query]);

  if (!open) return null;

  function go(item: ResultItem | undefined) {
    if (!item) return;
    onClose();
    navigate(item.to);
  }

  function handleKeyDown(event: KeyboardEvent<HTMLInputElement>) {
    if (event.key === 'Escape') {
      onClose();
    } else if (event.key === 'ArrowDown') {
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

  return (
    <div className="command-backdrop" onMouseDown={onClose}>
      <div
        className="command-panel"
        role="dialog"
        aria-modal="true"
        aria-label="Search Wealth Tracker"
        onMouseDown={(event) => event.stopPropagation()}
      >
        <div className="command-input-row">
          <IconSearch size={18} />
          <input
            ref={inputRef}
            type="search"
            value={query}
            onChange={(event) => setQuery(event.target.value)}
            onKeyDown={handleKeyDown}
            placeholder="Search assets, loans, policies or pages…"
            aria-label="Search"
            autoComplete="off"
          />
          <kbd>Esc</kbd>
        </div>
        <div className="command-results">
          {loading && !data && <p className="command-state muted">Searching your ledger…</p>}
          {error && <p className="command-state field-error">{error}</p>}
          {data && results.length === 0 && (
            <p className="command-state muted">No matches for “{query.trim()}”.</p>
          )}
          {results.map((item, index) => {
            const showGroup = item.group !== lastGroup;
            lastGroup = item.group;
            return (
              <div key={item.key}>
                {showGroup && <div className="command-group">{item.group}</div>}
                <button
                  type="button"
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
      </div>
    </div>
  );
}
