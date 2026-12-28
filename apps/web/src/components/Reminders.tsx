import { Link } from 'react-router-dom';
import type { ReminderKind, ReminderNotification } from '../api';
import {
  formatDateTime,
  formatInr,
  formatMonth,
  formatShortDate,
  relativeDueLabel,
} from '../format';
import { IconAssets, IconCalendar, IconCreditCard, IconInsurance } from './icons';

export const REMINDER_KIND_LABELS: Record<ReminderKind, string> = {
  emi: 'Loan EMI',
  insurance_premium: 'Insurance premium',
  loan_maturity: 'Loan maturity',
  gold_loan_maturity: 'Gold loan closing',
  credit_card_bill: 'Credit card bill',
  valuation: 'Monthly valuation',
  stale_valuation: 'Stale valuation',
};

function reminderIcon(kind: ReminderKind) {
  if (kind === 'insurance_premium') return <IconInsurance size={16} />;
  if (kind === 'emi' || kind === 'credit_card_bill') return <IconCreditCard size={16} />;
  if (kind === 'valuation' || kind === 'stale_valuation') return <IconAssets size={16} />;
  return <IconCalendar size={16} />;
}

function reminderHref(item: ReminderNotification): string | null {
  if (item.loan_id !== null) return `/loans/${item.loan_id}`;
  if (item.policy_id !== null) return '/insurance';
  if (item.asset_id !== null) return `/assets/${item.asset_id}`;
  if (item.kind === 'credit_card_bill' || item.credit_card_id !== null) {
    return '/credit-cards';
  }
  return null;
}

function reminderDueLabel(item: ReminderNotification): string | null {
  if (item.due_date === null) {
    if (item.period && /^\d{4}-\d{2}$/.test(item.period)) return formatMonth(item.period);
    return null;
  }
  if (item.days_until === null) return formatShortDate(item.due_date);
  return relativeDueLabel(item.days_until);
}

export function ReminderList({
  items,
  compact = false,
  onNavigate,
  onDismiss,
  onRestore,
  busyKey = null,
}: {
  items: ReminderNotification[];
  compact?: boolean;
  onNavigate?: () => void;
  onDismiss?: (item: ReminderNotification) => void;
  onRestore?: (item: ReminderNotification) => void;
  busyKey?: string | null;
}) {
  return (
    <ul className={`reminder-list${compact ? ' is-compact' : ''}`}>
      {items.map((item) => {
        const href = reminderHref(item);
        const dueLabel = reminderDueLabel(item);
        const emphasized =
          item.overdue || item.kind === 'stale_valuation' || item.kind === 'valuation';
        const isBusy = busyKey === item.item_key;
        const content = (
          <>
            <span
              className={`reminder-icon${emphasized ? ' reminder-icon-alert' : ''}`}
              aria-hidden="true"
            >
              {reminderIcon(item.kind)}
            </span>
            <span className="reminder-main">
              <span className="reminder-title">{item.title}</span>
              <span className="reminder-summary">{item.summary}</span>
              <span className="reminder-meta">
                <span>{REMINDER_KIND_LABELS[item.kind]}</span>
                {item.due_date !== null && (
                  <>
                    {' · '}
                    <span>{formatShortDate(item.due_date)}</span>
                  </>
                )}
                {dueLabel && (
                  <>
                    {' · '}
                    <span className={item.overdue ? 'upcoming-overdue-text' : undefined}>
                      {dueLabel}
                    </span>
                  </>
                )}
                {item.due_date === null && dueLabel && (
                  <>
                    {' · '}
                    <span>{dueLabel}</span>
                  </>
                )}
                {' · '}
                <span>Recorded {formatDateTime(item.occurred_at)}</span>
              </span>
            </span>
            {item.amount_paise !== null && (
              <span className="reminder-amount fig">{formatInr(item.amount_paise)}</span>
            )}
          </>
        );
        const hasAction = Boolean(onDismiss || onRestore);
        return (
          <li
            className={`reminder-item${hasAction ? ' reminder-item-with-action' : ''}`}
            key={item.id}
          >
            {href ? (
              <Link to={href} className="reminder-row" onClick={onNavigate}>
                {content}
              </Link>
            ) : (
              <div className="reminder-row">{content}</div>
            )}
            {onDismiss && (
              <button
                type="button"
                className="reminder-action-btn"
                aria-label={`Dismiss ${item.title}`}
                data-item-key={item.item_key}
                disabled={isBusy}
                onClick={() => onDismiss(item)}
              >
                {isBusy ? 'Dismissing…' : 'Dismiss'}
              </button>
            )}
            {onRestore && (
              <button
                type="button"
                className="reminder-action-btn"
                aria-label={`Restore ${item.title}`}
                data-item-key={item.item_key}
                disabled={isBusy}
                onClick={() => onRestore(item)}
              >
                {isBusy ? 'Restoring…' : 'Restore'}
              </button>
            )}
          </li>
        );
      })}
    </ul>
  );
}
