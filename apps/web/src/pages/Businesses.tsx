import { Link } from 'react-router-dom';
import { api, type Asset, type BusinessSummary } from '../api';
import {
  ActionMenu,
  EmptyState,
  ErrorBlock,
  Loading,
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
import { formatInr } from '../format';
import { useOwnerFilter } from '../ownerFilter';
import { useApi } from '../useApi';

interface BusinessItem {
  asset: Asset;
  summary: BusinessSummary | null;
}

export default function BusinessesPage() {
  const { owner, view, viewId } = useOwnerFilter();
  const ownerParam = owner ?? undefined;
  const viewParam = viewId ?? undefined;
  const viewKey = view ? `${view.id}:${view.members.join('|')}` : '';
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
  const totalCapital = items.reduce(
    (sum, item) => sum + (item.summary?.capital_balance_paise ?? item.asset.current_value_paise),
    0,
  );
  const totalInvested = items.reduce(
    (sum, item) => sum + (item.summary?.total_invested_paise ?? item.asset.invested_paise),
    0,
  );
  const totalProfit = items.reduce(
    (sum, item) => sum + (item.summary?.total_profit_paise ?? 0),
    0,
  );

  const subtitleParts = data
    ? [
        `${items.length} ${items.length === 1 ? 'business' : 'businesses'}`,
        `Total capital ${formatInr(totalCapital)}`,
        owner || view ? 'Shared business accounts' : null,
      ].filter(Boolean)
    : [];

  return (
    <div className="page businesses-page">
      <PageHead
        title="Businesses"
        sub={subtitleParts.join(' · ')}
        actions={
          <Link to="/assets?category=business&new=1" className="btn">
            <IconPlus size={16} /> Add business
          </Link>
        }
      />

      {loading && !data ? (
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
              tone="green"
            />
          </div>

          {items.length === 0 ? (
            <div className="card empty-card">
              <EmptyState title="No businesses yet">
                Add a business to track member capital accounts, investments, profit and
                withdrawals in one place.{' '}
                <Link to="/assets?category=business&new=1" className="lnk">
                  Add a business
                </Link>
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
                      <th scope="col" className="num">Members</th>
                      <th scope="col" className="num">Capital</th>
                      <th scope="col" className="num">Invested</th>
                      <th scope="col" className="num">Profit earned</th>
                      <th scope="col" className="num">XIRR</th>
                      <th scope="col">
                        <span className="sr-only">Actions</span>
                      </th>
                    </tr>
                  </thead>
                  <tbody>
                    {items.map(({ asset, summary }) => {
                      const capital = summary?.capital_balance_paise ?? asset.current_value_paise;
                      const invested = summary?.total_invested_paise ?? asset.invested_paise;
                      const profit = summary?.total_profit_paise ?? 0;
                      return (
                        <tr key={asset.id}>
                          <td>
                            <div className="business-name-cell">
                              <span className="summary-icon summary-icon-blue">
                                <IconBusiness size={17} />
                              </span>
                              <div>
                                <Link to={`/businesses/${asset.id}`} className="table-primary-link">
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
                            <ActionMenu
                              label={`Actions for ${asset.name}`}
                              actions={[
                                {
                                  label: 'View business',
                                  icon: <IconChevronRight size={15} />,
                                  to: `/businesses/${asset.id}`,
                                },
                              ]}
                            />
                          </td>
                        </tr>
                      );
                    })}
                  </tbody>
                </table>
              </div>

              <div className="mobile-card-list businesses-mobile-list">
                {items.map(({ asset, summary }) => {
                  const capital = summary?.capital_balance_paise ?? asset.current_value_paise;
                  const invested = summary?.total_invested_paise ?? asset.invested_paise;
                  const profit = summary?.total_profit_paise ?? 0;
                  return (
                    <Link key={asset.id} to={`/businesses/${asset.id}`} className="mobile-card">
                      <div className="mobile-card-row">
                        <div className="mobile-card-main">
                          <div className="mobile-card-title">{asset.name}</div>
                          <div className="mobile-card-meta">
                            {summary?.by_owner.length ?? 0} members · XIRR {summary?.xirr_pct ?? '—'}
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

          <Link to="/assets?category=business&new=1" className="fab" aria-label="Add business">
            <IconPlus size={24} />
          </Link>
        </>
      ) : null}
    </div>
  );
}
