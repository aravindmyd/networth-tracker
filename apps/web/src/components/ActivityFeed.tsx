import type { Activity } from '../api';
import { formatDate } from '../format';
import { EmptyState } from './ui';

/** Recent activity ledger rows. Agent-written entries carry the gold marker dot. */
export function ActivityFeed({ items }: { items: Activity[] }) {
  if (items.length === 0) {
    return (
      <EmptyState title="No activity yet">
        Changes to assets, loans, insurance and snapshots will appear here.
      </EmptyState>
    );
  }

  return (
    <div className="ledger activity-list">
      {items.map((item) => (
        <div className="row activity-row" key={item.id}>
          <span className="fig muted activity-date">{formatDate(item.occurred_at)}</span>
          <span className="activity-text">{item.summary}</span>
          {item.source === 'agent' ? (
            <span className="agent activity-agent">{item.actor || 'Agent'}</span>
          ) : null}
        </div>
      ))}
    </div>
  );
}
