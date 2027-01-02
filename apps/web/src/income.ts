import type { Income, IncomeCategory, IncomeEntry } from './api';
import { CHART_PALETTE } from './expenses';

export const INCOME_CATEGORY_OPTIONS: { value: IncomeCategory; label: string }[] = [
  { value: 'salary', label: 'Salary' },
  { value: 'freelance', label: 'Freelance' },
  { value: 'bonus', label: 'Bonus' },
  { value: 'rental', label: 'Rental' },
  { value: 'dividend', label: 'Dividend' },
  { value: 'interest', label: 'Interest' },
  { value: 'gift', label: 'Gift' },
  { value: 'other', label: 'Other' },
];

export const INCOME_CATEGORY_LABELS = new Map<IncomeCategory, string>(
  INCOME_CATEGORY_OPTIONS.map((opt) => [opt.value, opt.label]),
);

const INCOME_CATEGORY_COLORS: Record<IncomeCategory, string> = {
  salary: CHART_PALETTE[0],
  freelance: CHART_PALETTE[1],
  bonus: CHART_PALETTE[2],
  rental: CHART_PALETTE[3],
  dividend: CHART_PALETTE[4],
  interest: CHART_PALETTE[5],
  gift: CHART_PALETTE[6],
  other: CHART_PALETTE[7],
};

export interface IncomeCategorySummary {
  category: IncomeCategory;
  label: string;
  amountPaise: number;
  sharePct: number;
  color: string;
}

export function incomeCategoryLabel(category: IncomeCategory): string {
  return INCOME_CATEGORY_LABELS.get(category) ?? category;
}

export function incomeCategoryColor(category: IncomeCategory, index = 0): string {
  return INCOME_CATEGORY_COLORS[category] ?? CHART_PALETTE[index % CHART_PALETTE.length];
}

export function summarizeIncomeCategories(entries: IncomeEntry[]): IncomeCategorySummary[] {
  const totals = new Map<IncomeCategory, number>();
  let grandTotal = 0;
  for (const entry of entries) {
    totals.set(entry.category, (totals.get(entry.category) ?? 0) + entry.amount_paise);
    grandTotal += entry.amount_paise;
  }
  return [...totals.entries()]
    .map(([category, amountPaise], index) => ({
      category,
      label: incomeCategoryLabel(category),
      amountPaise,
      sharePct: grandTotal > 0 ? (amountPaise / grandTotal) * 100 : 0,
      color: incomeCategoryColor(category, index),
    }))
    .sort((a, b) => b.amountPaise - a.amountPaise);
}

export function unitemizedIncomeRows(
  monthRows: Income[],
  monthEntries: IncomeEntry[],
): Income[] {
  return monthRows.filter((row) => {
    if (row.take_home_paise <= 0) return false;
    const rowOwnerKey = (row.owner ?? '').toLowerCase();
    return !monthEntries.some(
      (entry) => (entry.owner ?? '').toLowerCase() === rowOwnerKey,
    );
  });
}
