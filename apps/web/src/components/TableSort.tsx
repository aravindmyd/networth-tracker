import type { ReactNode } from 'react';
import type { SortOption, SortState } from '../sorting';
import { tableColumnClass } from '../tableLayout';

export function SortHeader<K extends string>({
  label,
  column,
  sort,
  align = 'text',
  title,
  hint,
  onSort,
}: {
  label: string;
  column: K;
  sort: SortState<K>;
  align?: 'text' | 'num';
  title?: string;
  hint?: ReactNode;
  onSort: (key: K) => void;
}) {
  const active = sort.key === column;
  const ariaSort = active
    ? sort.direction === 'asc'
      ? 'ascending'
      : 'descending'
    : 'none';
  const button = (
    <button
      type="button"
      className={`sort-header-btn${active ? ' is-active' : ''}`}
      onClick={() => onSort(column)}
    >
      <span>{label}</span>
      <span className="sort-indicator" aria-hidden="true">
        {active ? (sort.direction === 'asc' ? '▲' : '▼') : '↕'}
      </span>
    </button>
  );
  return (
    <th
      scope="col"
      className={tableColumnClass(align)}
      aria-sort={ariaSort}
      title={title}
    >
      {hint ? (
        <span className="th-with-hint">
          {button}
          {hint}
        </span>
      ) : (
        button
      )}
    </th>
  );
}

export function MobileSortControl<K extends string>({
  label,
  options,
  sort,
  defaultDirection,
  onChange,
}: {
  label: string;
  options: readonly SortOption<K>[];
  sort: SortState<K>;
  defaultDirection: (key: K) => 'asc' | 'desc';
  onChange: (next: SortState<K>) => void;
}) {
  return (
    <div className="loans-mobile-sort">
      <label className="status-select-wrap">
        <span className="sr-only">{label}</span>
        <select
          className="input"
          aria-label={label}
          value={sort.key}
          onChange={(event) => {
            const key = event.target.value as K;
            onChange({ key, direction: defaultDirection(key) });
          }}
        >
          {options.map((option) => (
            <option key={option.value} value={option.value}>
              Sort: {option.label}
            </option>
          ))}
        </select>
      </label>
      <button
        type="button"
        className="btn-outline btn-sm loans-sort-dir-btn"
        aria-label={`Sort direction: ${sort.direction === 'asc' ? 'ascending' : 'descending'}. Toggle direction.`}
        onClick={() =>
          onChange({
            ...sort,
            direction: sort.direction === 'asc' ? 'desc' : 'asc',
          })
        }
      >
        {sort.direction === 'asc' ? '▲' : '▼'}
      </button>
    </div>
  );
}
