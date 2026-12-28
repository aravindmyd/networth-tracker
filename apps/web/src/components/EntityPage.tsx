import { useId, useRef, type KeyboardEvent as ReactKeyboardEvent, type ReactNode } from 'react';
import { Link } from 'react-router-dom';
import { ActionMenu, type MenuAction } from './ui';
import { IconChevronLeft, IconMoreHorizontal } from './icons';

export interface EntityTab<T extends string> {
  value: T;
  label: string;
}

export interface EntityPageProps<T extends string> {
  title: string;
  sub?: ReactNode;
  back: { to: string; label: string };
  summaryLabel: string;
  summary?: ReactNode;
  notices?: ReactNode;
  primaryAction?: ReactNode;
  moreActions?: MenuAction[];
  tabsLabel?: string;
  tabs?: EntityTab<T>[];
  activeTab?: T;
  onTabChange?: (tab: T) => void;
  overlays?: ReactNode;
  children: ReactNode;
}

/**
 * Shared detail-page template: breadcrumb row, title header with one primary action
 * and a More actions menu, compact summary strip, and accessible tabs.
 */
export function EntityPage<T extends string>({
  title,
  sub,
  back,
  summaryLabel,
  summary,
  notices,
  primaryAction,
  moreActions,
  tabsLabel,
  tabs,
  activeTab,
  onTabChange,
  overlays,
  children,
}: EntityPageProps<T>) {
  const baseId = useId();
  const tabRefs = useRef(new Map<T, HTMLButtonElement>());
  const panelId = `${baseId}-panel`;
  const tabList = tabs ?? [];
  const activeIndex = Math.max(
    0,
    tabList.findIndex((tab) => tab.value === activeTab),
  );
  const active = activeIndex >= 0 ? tabList[activeIndex] : undefined;

  function handleTabKeyDown(event: ReactKeyboardEvent<HTMLButtonElement>, index: number) {
    if (tabList.length === 0) return;
    let nextIndex: number | null = null;
    if (event.key === 'ArrowRight') nextIndex = (index + 1) % tabList.length;
    else if (event.key === 'ArrowLeft') nextIndex = (index - 1 + tabList.length) % tabList.length;
    else if (event.key === 'Home') nextIndex = 0;
    else if (event.key === 'End') nextIndex = tabList.length - 1;
    if (nextIndex === null) return;
    event.preventDefault();
    const next = tabList[nextIndex];
    onTabChange?.(next.value);
    window.requestAnimationFrame(() => tabRefs.current.get(next.value)?.focus());
  }

  return (
    <div className="page detail-page entity-page">
      <nav className="breadcrumb-row" aria-label="Breadcrumb">
        <ol>
          <li>
            <Link to={back.to} className="back-link">
              <IconChevronLeft size={16} />
              {back.label}
            </Link>
          </li>
          <li className="breadcrumb-current" aria-current="page">
            {title}
          </li>
        </ol>
      </nav>

      <header className="pagehead">
        <div className="pagehead-text">
          <h1>{title}</h1>
          {sub && <p className="sub">{sub}</p>}
        </div>
        {(primaryAction || (moreActions && moreActions.length > 0)) && (
          <div className="pagehead-actions">
            {primaryAction}
            {moreActions && moreActions.length > 0 && (
              <ActionMenu
                label="More actions"
                actions={moreActions}
                buttonClassName="btn-quiet entity-more-actions"
                trigger={
                  <>
                    <IconMoreHorizontal size={16} />
                    <span>More actions</span>
                  </>
                }
                menuWidth={228}
              />
            )}
          </div>
        )}
      </header>

      {notices}

      {summary && (
        <section className="entity-summary" aria-label={summaryLabel}>
          {summary}
        </section>
      )}

      {tabList.length > 0 ? (
        <>
          <div className="tabs entity-tabs" role="tablist" aria-label={tabsLabel}>
            {tabList.map((tab, index) => {
              const selected = tab.value === activeTab;
              return (
                <button
                  key={tab.value}
                  ref={(element) => {
                    if (element) tabRefs.current.set(tab.value, element);
                    else tabRefs.current.delete(tab.value);
                  }}
                  type="button"
                  id={`${baseId}-tab-${tab.value}`}
                  className={`tab${selected ? ' current' : ''}`}
                  role="tab"
                  aria-selected={selected}
                  aria-controls={panelId}
                  tabIndex={selected ? 0 : -1}
                  onClick={() => onTabChange?.(tab.value)}
                  onKeyDown={(event) => handleTabKeyDown(event, index)}
                >
                  {tab.label}
                </button>
              );
            })}
          </div>

          <div
            className="detail-panel entity-tabpanel"
            id={panelId}
            role="tabpanel"
            aria-labelledby={active ? `${baseId}-tab-${active.value}` : undefined}
            tabIndex={0}
          >
            {children}
          </div>
        </>
      ) : (
        children
      )}
      {overlays}
    </div>
  );
}
