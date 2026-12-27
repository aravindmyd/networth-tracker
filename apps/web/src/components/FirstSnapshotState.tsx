import type { ReactNode } from 'react';
import type { Snapshot } from '../api';
import { formatInrSummary, formatMonth, formatMonthShort } from '../format';

/**
 * Compact baseline summary rendered on Dashboard and History when only one
 * monthly snapshot exists, replacing the oversized single-dot line chart.
 */
export function FirstSnapshotState({
  snapshot,
  action,
}: {
  snapshot: Snapshot;
  action: ReactNode;
}) {
  const monthLabel = formatMonth(snapshot.month);
  const shortMonth = formatMonthShort(snapshot.month);

  return (
    <div className="first-snapshot">
      <div className="first-snapshot-summary">
        <div className="first-snapshot-primary">
          <span className="first-snapshot-label">Baseline · {monthLabel}</span>
          <span className="first-snapshot-value fig">
            {formatInrSummary(snapshot.net_worth_paise)}
          </span>
        </div>
        <dl className="first-snapshot-breakdown">
          <div className="first-snapshot-metric">
            <dt>Assets</dt>
            <dd className="fig">{formatInrSummary(snapshot.assets_paise)}</dd>
          </div>
          <div className="first-snapshot-metric">
            <dt>Liabilities</dt>
            <dd className={`fig${snapshot.liabilities_paise > 0 ? ' debit' : ''}`}>
              {formatInrSummary(snapshot.liabilities_paise)}
            </dd>
          </div>
        </dl>
      </div>

      <div className="first-snapshot-progress" aria-hidden="true">
        <div className="first-snapshot-track">
          <span className="first-snapshot-dot first-snapshot-dot-filled" />
          <span className="first-snapshot-line" />
          <span className="first-snapshot-dot first-snapshot-dot-next" />
        </div>
        <div className="first-snapshot-track-labels">
          <span>{shortMonth}</span>
          <span>Next month</span>
        </div>
      </div>

      <div className="first-snapshot-foot">
        <p className="first-snapshot-note">
          Record your next snapshot at month-end to unlock the trend chart.
        </p>
        <div className="first-snapshot-action">{action}</div>
      </div>
    </div>
  );
}
