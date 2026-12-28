import type { Activity } from '../api';
import { formatDateTime } from '../format';
import { IconAssets, IconHistory, IconInsurance, IconLoans } from './icons';
import { EmptyState } from './ui';

function activityIcon(action: string) {
  if (action.startsWith('loan')) return <IconLoans size={16} />;
  if (action.startsWith('insurance') || action.startsWith('policy')) {
    return <IconInsurance size={16} />;
  }
  if (
    action.startsWith('asset') ||
    action.startsWith('business') ||
    action.startsWith('investment')
  ) {
    return <IconAssets size={16} />;
  }
  return <IconHistory size={16} />;
}

/** Recent activity feed rows. Agent-written entries carry the gold marker dot. */
export function ActivityFeed({ items }: { items: Activity[] }) {
  if (items.length === 0) {
    return (
      <EmptyState title="No activity yet">
        Changes to assets, loans, insurance and snapshots will appear here.
      </EmptyState>
    );
  }

  return (
    <div className="activity-feed history-activity-feed">
      {items.map((item) => (
        <div className="activity-item" key={item.id}>
          <span className="activity-icon" aria-hidden="true">
            {activityIcon(item.action)}
          </span>
          <div className="activity-body">
            <div className="activity-summary">{item.summary}</div>
            <div className="activity-meta">
              <span className="fig">{formatDateTime(item.occurred_at)}</span>
              {item.source === 'agent' ? (
                <>
                  <span aria-hidden="true"> · </span>
                  <span className="agent activity-agent">{item.actor || 'Agent'}</span>
                </>
              ) : null}
            </div>
          </div>
        </div>
      ))}
    </div>
  );
}
