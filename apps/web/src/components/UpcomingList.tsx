import { Link } from 'react-router-dom';
import type { UpcomingItem } from '../api';
import { formatInr, formatShortDate } from '../format';
import {
  groupUpcomingItems,
  selectUpcomingAttention,
  UPCOMING_KIND_LABELS,
  upcomingDueLabel,
  upcomingHref,
  upcomingItemId,
  upcomingSeverity,
} from '../upcoming';
import { IconCalendar, IconCreditCard, IconInsurance } from './icons';

function upcomingIcon(kind: UpcomingItem['kind']) {
  if (kind === 'insurance_premium') return <IconInsurance size={16} />;
  if (kind === 'emi' || kind === 'credit_card_bill') return <IconCreditCard size={16} />;
  return <IconCalendar size={16} />;
}

function UpcomingRowItem({ item }: { item: UpcomingItem }) {
  const href = upcomingHref(item);
  const isOverdue = upcomingSeverity(item) === 'overdue';
  const content = (
    <>
      <span
        className={`upcoming-icon${isOverdue ? ' upcoming-icon-overdue' : ''}`}
        aria-hidden="true"
      >
        {upcomingIcon(item.kind)}
      </span>
      <span className="upcoming-main">
        <span className="upcoming-title">{item.title}</span>
        <span className="upcoming-meta">
          <span>{UPCOMING_KIND_LABELS[item.kind]}</span>
          {' · '}
          <span>{formatShortDate(item.due_date)}</span>
          {' · '}
          <span className={isOverdue ? 'upcoming-overdue-text' : undefined}>
            {upcomingDueLabel(item)}
          </span>
        </span>
      </span>
      {item.amount_paise !== null && (
        <span className="upcoming-amount fig">{formatInr(item.amount_paise)}</span>
      )}
    </>
  );
  return (
    <li className="upcoming-item">
      {href ? (
        <Link to={href} className="upcoming-row">
          {content}
        </Link>
      ) : (
        <div className="upcoming-row">{content}</div>
      )}
    </li>
  );
}

export function UpcomingGroups({ items }: { items: readonly UpcomingItem[] }) {
  const groups = groupUpcomingItems(items);

  if (groups.length === 0) return null;

  return (
    <div className="upcoming-groups">
      {groups.map((group) => (
        <div className="upcoming-group" key={group.label}>
          <h3 className="upcoming-group-title">{group.label}</h3>
          <ul className="upcoming-list">
            {group.items.map((item, index) => (
              <UpcomingRowItem key={`${upcomingItemId(item)}-${index}`} item={item} />
            ))}
          </ul>
        </div>
      ))}
    </div>
  );
}

/** Compact top-five attention list for the Dashboard (overdue first, then due soonest). */
export function UpcomingAttentionList({ items }: { items: readonly UpcomingItem[] }) {
  const visible = selectUpcomingAttention(items);
  if (visible.length === 0) return null;

  return (
    <ul className="upcoming-list attention-list">
      {visible.map((item, index) => (
        <UpcomingRowItem key={`${upcomingItemId(item)}-${index}`} item={item} />
      ))}
    </ul>
  );
}
