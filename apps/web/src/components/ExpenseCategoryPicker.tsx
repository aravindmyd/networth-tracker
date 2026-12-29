import { useEffect, useId, useMemo, useRef, useState, type KeyboardEvent } from 'react';
import { api, errorMessage, type ExpenseCategory } from '../api';
import {
  BUCKET_LABELS,
  canCreateExpenseCategory,
  filterExpenseCategories,
} from '../expenses';
import { IconCheck, IconChevronDown } from './icons';

type PickerOption =
  | { kind: 'uncategorized'; id: string; key: string }
  | { kind: 'category'; category: ExpenseCategory; id: string; key: string }
  | { kind: 'create'; name: string; key: string };

export interface ExpenseCategoryPickerProps {
  id?: string;
  /** Selectable/searchable categories. */
  categories: ExpenseCategory[];
  /**
   * All household categories, including hidden ones such as loan buckets, used only to
   * prevent offering inline creation for an existing category name.
   */
  knownCategories?: ExpenseCategory[];
  value: string;
  onChange: (categoryId: string) => void;
  onCategoryCreated: (category: ExpenseCategory) => void;
  disabled?: boolean;
}

export function ExpenseCategoryPicker({
  id,
  categories,
  knownCategories,
  value,
  onChange,
  onCategoryCreated,
  disabled = false,
}: ExpenseCategoryPickerProps) {
  const autoId = useId();
  const inputId = id ?? `exp-cat-picker-${autoId}`;
  const listboxId = `${inputId}-listbox`;

  const [open, setOpen] = useState(false);
  const [query, setQuery] = useState('');
  const [activeIndex, setActiveIndex] = useState(0);
  const [creating, setCreating] = useState(false);
  const [createError, setCreateError] = useState<string | null>(null);

  const containerRef = useRef<HTMLDivElement>(null);
  const inputRef = useRef<HTMLInputElement>(null);

  const selectedCategory = useMemo(
    () => (value ? categories.find((cat) => String(cat.id) === value) ?? null : null),
    [categories, value],
  );

  const selectedLabel = selectedCategory
    ? `${selectedCategory.name} (${BUCKET_LABELS[selectedCategory.bucket]})`
    : 'Uncategorized (counts as Wants)';

  const filtered = useMemo(
    () => filterExpenseCategories(categories, query),
    [categories, query],
  );

  const trimmedQuery = query.trim();
  const showCreate = canCreateExpenseCategory(knownCategories ?? categories, query);

  const options = useMemo<PickerOption[]>(() => {
    const items: PickerOption[] = [
      { kind: 'uncategorized', id: '', key: 'uncategorized' },
      ...filtered.map((category) => ({
        kind: 'category' as const,
        category,
        id: String(category.id),
        key: `cat-${category.id}`,
      })),
    ];
    if (showCreate) {
      items.push({ kind: 'create', name: trimmedQuery, key: 'create-new' });
    }
    return items;
  }, [filtered, showCreate, trimmedQuery]);

  // Keep active index within bounds when options change.
  useEffect(() => {
    setActiveIndex((prev) => {
      if (options.length === 0) return 0;
      return prev >= options.length ? options.length - 1 : prev;
    });
  }, [options.length]);

  // Close dropdown on outside click.
  useEffect(() => {
    if (!open) return;
    function handlePointerDown(event: MouseEvent) {
      if (containerRef.current && !containerRef.current.contains(event.target as Node)) {
        setOpen(false);
        setQuery('');
        setCreateError(null);
      }
    }
    document.addEventListener('mousedown', handlePointerDown);
    return () => document.removeEventListener('mousedown', handlePointerDown);
  }, [open]);

  function openMenu() {
    if (disabled || creating) return;
    setOpen(true);
    setCreateError(null);
    const currentIndex = options.findIndex(
      (opt) => (opt.kind === 'uncategorized' || opt.kind === 'category') && opt.id === value,
    );
    setActiveIndex(currentIndex >= 0 ? currentIndex : 0);
  }

  function closeMenu() {
    setOpen(false);
    setQuery('');
    setCreateError(null);
  }

  function selectValue(nextValue: string) {
    onChange(nextValue);
    closeMenu();
    inputRef.current?.focus();
  }

  async function handleCreateCategory(name: string) {
    const trimmed = name.trim();
    if (!trimmed || creating || disabled) return;
    setCreating(true);
    setCreateError(null);
    try {
      const created = await api.createExpenseCategory({ name: trimmed, bucket: 'wants' });
      onCategoryCreated(created);
      onChange(String(created.id));
      setQuery('');
      setOpen(false);
      inputRef.current?.focus();
    } catch (err) {
      setCreateError(errorMessage(err));
    } finally {
      setCreating(false);
    }
  }

  function handleKeyDown(event: KeyboardEvent<HTMLInputElement>) {
    if (disabled || creating) return;
    if (event.key === 'ArrowDown') {
      event.preventDefault();
      if (!open) {
        openMenu();
      } else {
        setActiveIndex((prev) => (prev + 1) % options.length);
      }
    } else if (event.key === 'ArrowUp') {
      event.preventDefault();
      if (!open) {
        openMenu();
      } else {
        setActiveIndex((prev) => (prev - 1 + options.length) % options.length);
      }
    } else if (event.key === 'Enter' && open) {
      event.preventDefault();
      const option = options[activeIndex];
      if (!option) return;
      if (option.kind === 'create') {
        void handleCreateCategory(option.name);
      } else {
        selectValue(option.id);
      }
    } else if (event.key === 'Escape' && open) {
      // Stop propagation so enclosing FormSheet does not dismiss when closing the dropdown.
      event.preventDefault();
      event.stopPropagation();
      closeMenu();
    }
  }

  const activeOption = open ? options[activeIndex] : undefined;
  const activeOptionId = activeOption ? `${inputId}-opt-${activeOption.key}` : undefined;

  return (
    <div className="exp-cat-picker" ref={containerRef}>
      <div className="exp-cat-picker-control">
        <input
          ref={inputRef}
          id={inputId}
          type="text"
          className="input exp-cat-picker-input"
          role="combobox"
          aria-expanded={open}
          aria-controls={listboxId}
          aria-autocomplete="list"
          aria-activedescendant={activeOptionId}
          disabled={disabled || creating}
          value={open ? query : selectedLabel}
          placeholder={open ? 'Search or add category…' : undefined}
          onFocus={() => {
            if (!open) openMenu();
          }}
          onClick={() => {
            if (!open) openMenu();
          }}
          onChange={(event) => {
            if (!open) setOpen(true);
            setQuery(event.target.value);
            setCreateError(null);
            setActiveIndex(0);
          }}
          onKeyDown={handleKeyDown}
          autoComplete="off"
        />
        <button
          type="button"
          className="exp-cat-picker-toggle"
          tabIndex={-1}
          aria-label={open ? 'Close categories' : 'Open categories'}
          disabled={disabled || creating}
          onMouseDown={(event) => {
            event.preventDefault();
            if (open) {
              closeMenu();
            } else {
              openMenu();
              inputRef.current?.focus();
            }
          }}
        >
          <IconChevronDown size={16} />
        </button>
      </div>

      {open && (
        <div
          id={listboxId}
          role="listbox"
          className="exp-cat-picker-menu"
          aria-label="Expense categories"
        >
          {options.map((option, index) => {
            const isActive = index === activeIndex;
            if (option.kind === 'uncategorized') {
              const isSelected = value === '';
              return (
                <button
                  key={option.key}
                  id={`${inputId}-opt-${option.key}`}
                  type="button"
                  role="option"
                  aria-selected={isSelected}
                  className={`exp-cat-picker-option${isActive ? ' is-active' : ''}${isSelected ? ' is-selected' : ''}`}
                  onMouseEnter={() => setActiveIndex(index)}
                  onMouseDown={(event) => event.preventDefault()}
                  onClick={() => selectValue('')}
                >
                  <span className="exp-cat-picker-option-label">
                    Uncategorized <span className="muted">(counts as Wants)</span>
                  </span>
                  {isSelected && <IconCheck size={15} className="exp-cat-picker-check" />}
                </button>
              );
            }
            if (option.kind === 'category') {
              const isSelected = value === option.id;
              return (
                <button
                  key={option.key}
                  id={`${inputId}-opt-${option.key}`}
                  type="button"
                  role="option"
                  aria-selected={isSelected}
                  className={`exp-cat-picker-option${isActive ? ' is-active' : ''}${isSelected ? ' is-selected' : ''}`}
                  onMouseEnter={() => setActiveIndex(index)}
                  onMouseDown={(event) => event.preventDefault()}
                  onClick={() => selectValue(option.id)}
                >
                  <span className="exp-cat-picker-option-label">
                    <span>{option.category.name}</span>
                    <span className="muted exp-cat-picker-bucket">
                      {BUCKET_LABELS[option.category.bucket]}
                    </span>
                  </span>
                  {isSelected && <IconCheck size={15} className="exp-cat-picker-check" />}
                </button>
              );
            }
            return (
              <button
                key={option.key}
                id={`${inputId}-opt-${option.key}`}
                type="button"
                role="option"
                aria-selected={false}
                disabled={creating}
                className={`exp-cat-picker-option exp-cat-picker-add${isActive ? ' is-active' : ''}`}
                onMouseEnter={() => setActiveIndex(index)}
                onMouseDown={(event) => event.preventDefault()}
                onClick={() => void handleCreateCategory(option.name)}
              >
                <span>{creating ? `Adding "${option.name}"…` : `+ Add "${option.name}"`}</span>
              </button>
            );
          })}
          {filtered.length === 0 && !showCreate && (
            <div className="exp-cat-picker-empty muted">No matching categories.</div>
          )}
        </div>
      )}

      {createError && (
        <p className="exp-cat-picker-error" role="alert">
          {createError}
        </p>
      )}
    </div>
  );
}
