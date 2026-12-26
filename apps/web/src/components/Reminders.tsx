import { Link } from 'react-router-dom';
import type { ReminderKind, ReminderNotification } from '../api';
import { formatDateTime, formatInr, formatMonth, formatShortDate } from '../format';
import { IconAssets, IconCalendar, IconCreditCard, IconInsurance } from './icons';

export const REMINDER_KIND_LABELS: Record<ReminderKind, string> = {
  emi: 'Loan EMI',
  insurance_premium: 'Insurance premium',
  loan_maturity: 'Loan maturity',
  gold_loan_maturity: 'Gold loan closing',
  valuation: 'Monthly valuation',
  stale_valuation: 'Stale valuation',
};

function reminderIcon(kind: ReminderKind) {
  if (kind === 'insurance_premium') return <IconInsurance size={16} />;
  if (kind === 'emi') return <IconCreditCard size={16} />;
  if (kind === 'valuation' || kind === 'stale_valuation') return <IconAssets size={16} />;
  return <IconCalendar size={16} />;
}

function reminderHref(item: ReminderNotification): string | null {
  if (item.loan_id !== null) return `/loans/${item.loan_id}`;
  if (item.policy_id !== null) return '/insurance';
  if (item.asset_id !== null) return `/assets/${item.asset_id}`;
  return null;
}

function reminderDueLabel(item: ReminderNotification): string | null {
  if (item.due_date === null) {
    if (item.period && /^\d{4}-\d{2}$/.test(item.period)) return formatMonth(item.period);
    return null;
  }
  if (item.days_until === null) return formatShortDate(item.due_date);
  if (item.days_until < 0) {
    const days = Math.abs(item.days_until);
    return `Overdue by ${days} ${days === 1 ? 'day' : 'days'}`;
  }
  if (item.days_until === 0) return 'Due today';
  if (item.days_until === 1) return 'Due tomorrow';
  return `Due in ${item.days_until} days`;
}

export function ReminderList({
  items,
  compact = false,
  onNavigate,
}: {
  items: ReminderNotification[];
  compact?: boolean;
  onNavigate?: () => void;
}) {
  return (
    <ul className={`reminder-list${compact ? ' is-compact' : ''}`}>
      {items.map((item) => {
        const href = reminderHref(item);
        const dueLabel = reminderDueLabel(item);
        const emphasized =
          item.overdue || item.kind === 'stale_valuation' || item.kind === 'valuation';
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
        return (
          <li className="reminder-item" key={item.id}>
            {href ? (
              <Link to={href} className="reminder-row" onClick={onNavigate}>
                {content}
              </Link>
            ) : (
              <div className="reminder-row">{content}</div>
            )}
          </li>
        );
      })}
    </ul>
  );
}
