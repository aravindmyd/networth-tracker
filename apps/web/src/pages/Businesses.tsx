import { useRef, useState, type FormEvent, type RefObject } from 'react';
import { Link, useNavigate, useSearchParams } from 'react-router-dom';
import { api, errorMessage, type Asset, type AssetCreateInput, type BusinessSummary } from '../api';
import { FormPanel } from '../components/FormPanel';
import { scrollToTop } from '../focus';
import {
  EmptyState,
  ErrorBlock,
  ErrorNote,
  Field,
  Loading,
  Notice,
  PageHead,
  StatCard,
} from '../components/ui';
import {
  IconBusiness,
  IconChevronRight,
  IconPlus,
  IconTrendingUp,
  IconUsers,
} from '../components/icons';
import { formatInr, rupeesToPaise } from '../format';
import { useOwnerFilter } from '../ownerFilter';
import { useApi } from '../useApi';

interface BusinessItem {
  asset: Asset;
  summary: BusinessSummary | null;
}

function matchesBusiness(item: BusinessItem, query: string): boolean {
  const q = query.trim().toLowerCase();
  if (!q) return true;
  if (item.asset.name.toLowerCase().includes(q)) return true;
  if ((item.asset.notes ?? '').toLowerCase().includes(q)) return true;
  const memberNames = new Set<string>();
  for (const row of item.summary?.by_owner ?? []) {
    if (row.owner) memberNames.add(row.owner.toLowerCase());
  }
  for (const name of Object.keys(item.asset.owner_allocations ?? {})) {
    memberNames.add(name.toLowerCase());
  }
  for (const name of memberNames) {
    if (name.includes(q)) return true;
  }
  return false;
}

export default function BusinessesPage() {
  const navigate = useNavigate();
  const [searchParams, setSearchParams] = useSearchParams();
  const { owner, view, viewId, defaultOwnerName } = useOwnerFilter();
  const ownerParam = owner ?? undefined;
  const viewParam = viewId ?? undefined;
  const viewKey = view ? `${view.id}:${view.members.join('|')}` : '';
  const showForm = searchParams.get('new') === '1';
  const [search, setSearch] = useState('');
  const [notice, setNotice] = useState<string | null>(null);
  const addButtonRef = useRef<HTMLButtonElement>(null);

  const { data, loading, error, reload } = useApi<BusinessItem[]>(async () => {
    const assets = await api.listAssets('active', ownerParam, 'business', viewParam);
    const summaries = await Promise.all(
      assets.map(async (asset) => {
        try {
          return await api.getBusinessSummary(asset.id);
        } catch {
          return null;
        }
      }),
    );
    return assets.map((asset, index) => ({ asset, summary: summaries[index] }));
  }, [ownerParam, viewParam, viewKey]);

  const items = data ?? [];
  const q = search.trim();
  const filtered = q ? items.filter((item) => matchesBusiness(item, q)) : items;
  const totalCapital = filtered.reduce(
    (sum, item) => sum + (item.summary?.capital_balance_paise ?? item.asset.current_value_paise),
    0,
  );
  const totalInvested = filtered.reduce(
    (sum, item) => sum + (item.summary?.total_invested_paise ?? item.asset.invested_paise),
    0,
  );
  const totalProfit = filtered.reduce(
    (sum, item) => sum + (item.summary?.total_profit_paise ?? 0),
    0,
  );

  function openForm() {
    setNotice(null);
    const next = new URLSearchParams(searchParams);
    next.set('new', '1');
    setSearchParams(next, { replace: true });
    scrollToTop();
  }

  function closeForm() {
    const next = new URLSearchParams(searchParams);
    next.delete('new');
    setSearchParams(next, { replace: true });
  }

  function handleCreated(created: Asset) {
    closeForm();
    setNotice(`${created.name} added.`);
    reload();
  }

  const subtitleParts = data
    ? [
        `${items.length} ${items.length === 1 ? 'business' : 'businesses'}`,
        `Total capital ${formatInr(
          items.reduce(
            (sum, item) => sum + (item.summary?.capital_balance_paise ?? item.asset.current_value_paise),
            0,
          ),
        )}`,
        owner || view ? 'Shared business accounts' : null,
      ].filter(Boolean)
    : [];

  return (
    <div className="page businesses-page">
      <PageHead
        title="Businesses"
        sub={subtitleParts.join(' · ')}
        actions={
          !showForm ? (
            <button ref={addButtonRef} type="button" className="btn" onClick={openForm}>
              <IconPlus size={16} /> Add business
            </button>
          ) : undefined
        }
      />

      {notice && <Notice>{notice}</Notice>}

      {showForm ? (
        <AddBusinessForm
          defaultOwner={defaultOwnerName}
          returnFocusRef={addButtonRef}
          onCreated={handleCreated}
          onCancel={closeForm}
        />
      ) : loading && !data ? (
        <Loading label="Loading businesses…" />
      ) : error ? (
        <ErrorBlock message={error} onRetry={reload} />
      ) : data ? (
        <>
          <div className="summary-cards summary-cards-3">
            <StatCard
              label="Total capital"
              value={formatInr(totalCapital)}
              icon={<IconBusiness size={20} />}
              tone="blue"
            />
            <StatCard
              label="Total invested"
              value={formatInr(totalInvested)}
              icon={<IconUsers size={20} />}
              tone="blue"
            />
            <StatCard
              label="Profit earned"
              value={formatInr(totalProfit)}
              icon={<IconTrendingUp size={20} />}
              tone={totalProfit < 0 ? 'red' : 'green'}
            />
          </div>

          {items.length > 0 && (
            <div className="filter-bar">
              <div className="filter-controls">
                <label className="search-field">
                  <span className="sr-only">Search businesses</span>
                  <input
                    type="search"
                    className="input"
                    value={search}
                    onChange={(event) => setSearch(event.target.value)}
                    placeholder="Search businesses, family members or notes…"
                    aria-label="Search businesses"
                  />
                </label>
              </div>
            </div>
          )}

          {items.length === 0 ? (
            <div className="card empty-card">
              <EmptyState title="No businesses yet">
                Add a business to track family member capital accounts, investments, profit and
                withdrawals in one place.{' '}
                <button type="button" className="lnk-btn" onClick={openForm}>
                  Add a business
                </button>
              </EmptyState>
            </div>
          ) : filtered.length === 0 ? (
            <div className="card empty-card">
              <EmptyState title="No businesses match your search">
                Try a different name, family member or note.{' '}
                <button type="button" className="lnk-btn" onClick={() => setSearch('')}>
                  Clear search
                </button>
              </EmptyState>
            </div>
          ) : (
            <>
              <div
                className="table-card desktop-only"
                role="region"
                aria-label="Businesses table"
                tabIndex={0}
              >
                <table className="data-table businesses-table">
                  <thead>
                    <tr>
                      <th scope="col">Business</th>
                      <th scope="col" className="num">Family members</th>
                      <th scope="col" className="num">Capital</th>
                      <th scope="col" className="num">Invested</th>
                      <th scope="col" className="num">Profit earned</th>
                      <th scope="col" className="num">XIRR</th>
                      <th scope="col">
                        <span className="sr-only">Open</span>
                      </th>
                    </tr>
                  </thead>
                  <tbody>
                    {filtered.map(({ asset, summary }) => {
                      const capital = summary?.capital_balance_paise ?? asset.current_value_paise;
                      const invested = summary?.total_invested_paise ?? asset.invested_paise;
                      const profit = summary?.total_profit_paise ?? 0;
                      const detailPath = `/businesses/${asset.id}`;
                      return (
                        <tr
                          key={asset.id}
                          className="row-clickable"
                          onClick={(event) => {
                            if ((event.target as HTMLElement).closest('a, button')) return;
                            navigate(detailPath);
                          }}
                        >
                          <td>
                            <div className="business-name-cell">
                              <span className="summary-icon summary-icon-blue">
                                <IconBusiness size={17} />
                              </span>
                              <div>
                                <Link to={detailPath} className="table-primary-link">
                                  {asset.name}
                                </Link>
                                <div className="table-secondary-text">
                                  {asset.status === 'active' ? 'Active business' : asset.status}
                                </div>
                              </div>
                            </div>
                          </td>
                          <td className="num fig">{summary?.by_owner.length ?? '—'}</td>
                          <td className="num fig strong">{formatInr(capital)}</td>
                          <td className="num fig">{formatInr(invested)}</td>
                          <td className={`num fig ${profit > 0 ? 'gain' : profit < 0 ? 'loss' : 'muted'}`}>
                            {formatInr(profit)}
                          </td>
                          <td className="num fig">{summary?.xirr_pct ?? '—'}</td>
                          <td className="cell-action">
                            <Link
                              to={detailPath}
                              className="icon-btn"
                              aria-label={`Open ${asset.name}`}
                            >
                              <IconChevronRight size={18} />
                            </Link>
                          </td>
                        </tr>
                      );
                    })}
                  </tbody>
                </table>
              </div>

              <div className="mobile-card-list businesses-mobile-list">
                {filtered.map(({ asset, summary }) => {
                  const capital = summary?.capital_balance_paise ?? asset.current_value_paise;
                  const invested = summary?.total_invested_paise ?? asset.invested_paise;
                  const profit = summary?.total_profit_paise ?? 0;
                  const memberCount = summary?.by_owner.length ?? 0;
                  return (
                    <Link key={asset.id} to={`/businesses/${asset.id}`} className="mobile-card">
                      <div className="mobile-card-row">
                        <div className="mobile-card-main">
                          <div className="mobile-card-title">{asset.name}</div>
                          <div className="mobile-card-meta">
                            {memberCount} {memberCount === 1 ? 'family member' : 'family members'} · XIRR{' '}
                            {summary?.xirr_pct ?? '—'}
                          </div>
                        </div>
                        <div className="mobile-card-side">
                          <div className="mobile-card-value fig">{formatInr(capital)}</div>
                          <div className={`mobile-card-change fig ${profit > 0 ? 'gain' : profit < 0 ? 'loss' : 'flat'}`}>
                            Profit {formatInr(profit)}
                          </div>
                        </div>
                        <IconChevronRight size={18} className="mobile-card-chevron" />
                      </div>
                      <div className="mobile-card-foot">
                        <span>Invested {formatInr(invested)}</span>
                      </div>
                    </Link>
                  );
                })}
              </div>
            </>
          )}

          <button type="button" className="fab" aria-label="Add business" onClick={openForm}>
            <IconPlus size={24} />
          </button>
        </>
      ) : null}
    </div>
  );
}

function AddBusinessForm({
  defaultOwner,
  returnFocusRef,
  onCreated,
  onCancel,
}: {
  defaultOwner: string;
  returnFocusRef: RefObject<HTMLElement | null>;
  onCreated: (asset: Asset) => void;
  onCancel: () => void;
}) {
  const [name, setName] = useState('');
  const [owner, setOwner] = useState(defaultOwner);
  const [invested, setInvested] = useState('');
  const [acquiredOn, setAcquiredOn] = useState('');
  const [notes, setNotes] = useState('');
  const [error, setError] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);
  const { data: owners } = useApi(() => api.listOwners(), []);
  const activeOwners = (owners ?? []).filter((item) => item.active);

  async function handleSubmit(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    if (busy) return;
    const trimmedName = name.trim();
    if (!trimmedName) {
      setError('Enter a name for the business.');
      return;
    }
    const investedPaise = invested.trim() === '' ? 0 : rupeesToPaise(invested);
    if (investedPaise === null || investedPaise < 0) {
      setError('Enter the opening investment in rupees, for example 1000000.');
      return;
    }

    const body: AssetCreateInput = {
      category: 'business',
      name: trimmedName,
      invested_paise: investedPaise,
    };
    if (owner) body.owner_allocations = { [owner]: 100 };
    if (acquiredOn) body.acquired_on = acquiredOn;
    if (notes.trim()) body.notes = notes.trim();

    setBusy(true);
    setError(null);
    try {
      const created = await api.createAsset(body);
      onCreated(created);
    } catch (err) {
      setError(errorMessage(err));
      setBusy(false);
    }
  }

  return (
    <FormPanel
      title="Add business"
      eyebrow="Businesses"
      intro="Add a business and its opening investment. Additional capital, profit and withdrawals are tracked in its capital account."
      headingId="add-business-title"
      onCancel={onCancel}
      busy={busy}
      returnFocusRef={returnFocusRef}
      showHeaderCancel={false}
    >
      <form className="form edit-form" onSubmit={handleSubmit} noValidate>
        <section className="edit-form-section" aria-labelledby="add-business-basics-title">
          <div className="edit-form-section-head">
            <h3 id="add-business-basics-title" className="serif form-subhead">
              Basic details
            </h3>
          </div>
          <div className="form-grid form-grid-2">
            <Field label="Business name" htmlFor="business-name">
              <input
                id="business-name"
                className="input"
                type="text"
                value={name}
                onChange={(event) => setName(event.target.value)}
                placeholder="e.g. Corner Bakery"
                autoComplete="off"
                required
              />
            </Field>
            <Field label="Family member" htmlFor="business-owner">
              <select
                id="business-owner"
                className="input"
                value={owner}
                onChange={(event) => setOwner(event.target.value)}
              >
                <option value="">Unassigned</option>
                {activeOwners.map((item) => (
                  <option key={item.id} value={item.name}>
                    {item.name}
                  </option>
                ))}
              </select>
            </Field>
          </div>
        </section>

        <section className="edit-form-section" aria-labelledby="add-business-capital-title">
          <div className="edit-form-section-head">
            <h3 id="add-business-capital-title" className="serif form-subhead">
              Opening capital
            </h3>
          </div>
          <div className="form-grid form-grid-2">
            <Field
              label="Opening investment (₹)"
              htmlFor="business-invested"
              hint="Initial capital put into the business. Later additions go in Transactions."
            >
              <input
                id="business-invested"
                className="input fig"
                type="text"
                inputMode="decimal"
                value={invested}
                onChange={(event) => setInvested(event.target.value)}
                placeholder="e.g. 1000000"
                autoComplete="off"
              />
            </Field>
            <Field
              label="Start date"
              htmlFor="business-acquired"
              hint="Optional. Helps calculate XIRR from the opening investment."
            >
              <input
                id="business-acquired"
                className="input"
                type="date"
                value={acquiredOn}
                onChange={(event) => setAcquiredOn(event.target.value)}
              />
            </Field>
          </div>
        </section>

        <section className="edit-form-section" aria-labelledby="add-business-notes-title">
          <div className="edit-form-section-head">
            <h3 id="add-business-notes-title" className="serif form-subhead">
              Notes
            </h3>
          </div>
          <Field label="Notes" htmlFor="business-notes" hint="Optional.">
            <textarea
              id="business-notes"
              className="input textarea"
              rows={2}
              value={notes}
              onChange={(event) => setNotes(event.target.value)}
              placeholder="Optional context about this business"
            />
          </Field>
        </section>

        {error && <ErrorNote message={error} />}

        <div className="form-actions">
          <button type="submit" className="btn" disabled={busy}>
            {busy ? 'Adding…' : 'Add business'}
          </button>
          <button type="button" className="btn-quiet" onClick={onCancel} disabled={busy}>
            Cancel
          </button>
        </div>
      </form>
    </FormPanel>
  );
}
