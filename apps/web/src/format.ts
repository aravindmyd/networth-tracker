// Money, percentage and date formatting. Money from the API is always integer paise.
// Mirrors wealthtracker.domain.formatting so the SPA and backend read the same.

const CRORE_PAISE = 10_000_000 * 100;
const LAKH_PAISE = 100_000 * 100;
const MIN_COMPACT_PAISE = 10_000 * 100;

function groupIndian(digits: string): string {
  if (digits.length <= 3) return digits;
  const head = digits.slice(0, -3);
  const tail = digits.slice(-3);
  const groups: string[] = [];
  let rest = head;
  while (rest.length > 0) {
    groups.push(rest.slice(-2));
    rest = rest.slice(0, -2);
  }
  groups.reverse();
  return [...groups, tail].join(',');
}

/** Full exact Indian-grouped rupees from paise, e.g. 1018857300 -> "₹1,01,88,573". */
export function formatInrFull(paise: number): string {
  const amount = Math.trunc(paise);
  const sign = amount < 0 ? '-' : '';
  const abs = Math.abs(amount);
  const rupees = Math.floor(abs / 100);
  const fraction = abs % 100;
  const grouped = groupIndian(String(rupees));
  if (fraction !== 0) {
    return `${sign}₹${grouped}.${String(fraction).padStart(2, '0')}`;
  }
  return `${sign}₹${grouped}`;
}

/** Exact Indian-grouped rupees from paise; keeps paise only when non-zero. */
export function formatInr(paise: number): string {
  return formatInrFull(paise);
}

/**
 * Whole-rupee summary: rounds half-up to the nearest rupee, Indian grouping, sign kept,
 * no decimals. Use on summary cards and dashboard figures; ledgers stay exact.
 */
export function formatInrSummary(paise: number): string {
  const amount = Math.trunc(paise);
  const abs = Math.abs(amount);
  const rupees = Math.floor((abs + 50) / 100);
  const sign = amount < 0 && rupees !== 0 ? '-' : '';
  return `${sign}₹${groupIndian(String(rupees))}`;
}

/**
 * Compact Indian money for dense layouts.
 * At least ₹1 crore -> "₹1.14 Cr" (2 decimals). At least ₹10,000 -> "₹60.3 L" (1 decimal).
 * Below that, the full grouped figure.
 */
export function formatCompact(paise: number): string {
  const amount = Math.trunc(paise);
  const sign = amount < 0 ? '-' : '';
  const abs = Math.abs(amount);
  if (abs >= CRORE_PAISE) return `${sign}₹${(abs / CRORE_PAISE).toFixed(2)} Cr`;
  if (abs >= MIN_COMPACT_PAISE) return `${sign}₹${(abs / LAKH_PAISE).toFixed(1)} L`;
  return formatInr(amount);
}

/** The API already sends percentages formatted to one decimal with a % sign. Passthrough. */
export function formatPercent(value: string): string {
  return value;
}

/** A rupee amount per unit (metal rates): 7245.5 -> "₹7,245.50". */
export function formatRateValue(value: number | string | null | undefined): string {
  if (value === null || value === undefined || value === '') return '—';
  const n = typeof value === 'string' ? Number(value) : value;
  if (!Number.isFinite(n)) return '—';
  return `₹${n.toLocaleString('en-IN', { minimumFractionDigits: 2, maximumFractionDigits: 2 })}`;
}

/** Annual rate (number or numeric string) without trailing zeros: 10.5 -> "10.5". */
export function formatRateNumber(value: number | string | null | undefined): string {
  if (value === null || value === undefined || value === '') return '0';
  const n = typeof value === 'string' ? Number(value) : value;
  if (!Number.isFinite(n)) return '0';
  return String(Number(n.toFixed(4)));
}

function partsInKolkata(date: Date): { year: string; month: string; day: string } {
  const parts = new Intl.DateTimeFormat('en-GB', {
    timeZone: 'Asia/Kolkata',
    year: 'numeric',
    month: '2-digit',
    day: '2-digit',
  }).formatToParts(date);
  const get = (type: string) => parts.find((p) => p.type === type)?.value ?? '';
  return { year: get('year'), month: get('month'), day: get('day') };
}

/** Today's date in the business timezone, as YYYY-MM-DD. */
export function todayKolkata(): string {
  const { year, month, day } = partsInKolkata(new Date());
  return `${year}-${month}-${day}`;
}

/** Current month in the business timezone, as YYYY-MM. */
export function currentMonthKolkata(): string {
  return todayKolkata().slice(0, 7);
}

/** Local calendar date as YYYY-MM-DD, for date input defaults. */
export function todayISO(): string {
  const now = new Date();
  return `${now.getFullYear()}-${String(now.getMonth() + 1).padStart(2, '0')}-${String(now.getDate()).padStart(2, '0')}`;
}

/** Add calendar months to an ISO date, clamping to the last day of the target month. */
export function addMonthsIso(dateISO: string, months: number): string {
  const m = /^(\d{4})-(\d{2})-(\d{2})$/.exec(dateISO);
  if (!m) return dateISO;
  const year = Number(m[1]);
  const monthIndex = Number(m[2]) - 1 + months;
  const targetYear = year + Math.floor(monthIndex / 12);
  const targetMonth = ((monthIndex % 12) + 12) % 12;
  const lastDay = new Date(targetYear, targetMonth + 1, 0).getDate();
  const day = Math.min(Number(m[3]), lastDay);
  return `${targetYear}-${String(targetMonth + 1).padStart(2, '0')}-${String(day).padStart(2, '0')}`;
}

/**
 * Compact DD/MM/YYYY date from an ISO date ("2026-12-25") or a timestamp (rendered in
 * Asia/Kolkata). Used for detail metadata and inline confirmation or notice prose; tables,
 * cards and due-date labels use formatShortDate.
 */
export function formatDate(value: string | null | undefined): string {
  if (!value) return '—';
  const dateOnly = /^(\d{4})-(\d{2})-(\d{2})$/.exec(value);
  if (dateOnly) return `${dateOnly[3]}/${dateOnly[2]}/${dateOnly[1]}`;
  const hasZone = /[zZ]$|[+-]\d{2}:?\d{2}$/.test(value);
  const normalised = hasZone ? value : `${value.replace(' ', 'T')}Z`;
  const date = new Date(normalised);
  if (Number.isNaN(date.getTime())) {
    const m = /^(\d{4})-(\d{2})-(\d{2})/.exec(value);
    return m ? `${m[3]}/${m[2]}/${m[1]}` : value;
  }
  const { year, month, day } = partsInKolkata(date);
  return `${day}/${month}/${year}`;
}

/** Date and 24-hour time in Asia/Kolkata from an API timestamp, e.g. "26/12/2026, 14:05 IST". */
export function formatDateTime(value: string | null | undefined): string {
  if (!value) return '—';
  const hasZone = /[zZ]$|[+-]\d{2}:?\d{2}$/.test(value);
  const date = new Date(hasZone ? value : `${value.replace(' ', 'T')}Z`);
  if (Number.isNaN(date.getTime())) return formatDate(value);
  const parts = new Intl.DateTimeFormat('en-GB', {
    timeZone: 'Asia/Kolkata',
    year: 'numeric',
    month: '2-digit',
    day: '2-digit',
    hour: '2-digit',
    minute: '2-digit',
    hourCycle: 'h23',
  }).formatToParts(date);
  const get = (type: string) => parts.find((p) => p.type === type)?.value ?? '';
  return `${get('day')}/${get('month')}/${get('year')}, ${get('hour')}:${get('minute')} IST`;
}

/** Human-facing calendar date for tables, cards, due dates and reminders, e.g. "05 Jan 2019". */
export function formatShortDate(value: string | null | undefined): string {
  if (!value) return '—';
  const dateOnly = /^(\d{4})-(\d{2})-(\d{2})/.exec(value);
  let year: string;
  let month: string;
  let day: string;
  if (dateOnly) {
    year = dateOnly[1];
    month = dateOnly[2];
    day = dateOnly[3];
  } else {
    const hasZone = /[zZ]$|[+-]\d{2}:?\d{2}$/.test(value);
    const date = new Date(hasZone ? value : `${value.replace(' ', 'T')}Z`);
    if (Number.isNaN(date.getTime())) return value;
    ({ year, month, day } = partsInKolkata(date));
  }
  const index = Number(month) - 1;
  const name = MONTHS[index];
  const dayNumber = Number(day);
  return name ? `${dayNumber} ${name.slice(0, 3)} ${year}` : value;
}

const MONTHS = [
  'January',
  'February',
  'March',
  'April',
  'May',
  'June',
  'July',
  'August',
  'September',
  'October',
  'November',
  'December',
];

/** "2026-12" -> "December 2026". */
export function formatMonth(month: string): string {
  const m = /^(\d{4})-(\d{2})/.exec(month);
  if (!m) return month;
  const index = Number(m[2]) - 1;
  const name = MONTHS[index];
  return name ? `${name} ${m[1]}` : month;
}

/** "2026-12" -> "Dec 2026", for chart axes. */
export function formatMonthShort(month: string): string {
  const m = /^(\d{4})-(\d{2})/.exec(month);
  if (!m) return month;
  const index = Number(m[2]) - 1;
  const name = MONTHS[index];
  return name ? `${name.slice(0, 3)} ${m[1]}` : month;
}

/** "2026-07" -> "Jul", for compact bar chart axes. */
export function formatMonthTick(month: string): string {
  const m = /^(\d{4})-(\d{2})/.exec(month);
  if (!m) return month;
  const name = MONTHS[Number(m[2]) - 1];
  return name ? name.slice(0, 3) : month;
}

/** Days from today (Asia/Kolkata) until an ISO date. Negative means overdue. */
export function daysUntil(dateISO: string): number | null {
  const m = /^(\d{4})-(\d{2})-(\d{2})/.exec(dateISO);
  if (!m) return null;
  const target = Date.UTC(Number(m[1]), Number(m[2]) - 1, Number(m[3]));
  const today = todayKolkata();
  const [ty, tm, td] = today.split('-').map(Number);
  const now = Date.UTC(ty, tm - 1, td);
  return Math.round((target - now) / 86_400_000);
}

/**
 * Shared relative due wording from a day offset: "Overdue by 3 days", "Due today",
 * "Due tomorrow", "Due in 9 days".
 */
export function relativeDueLabel(days: number): string {
  if (days < -1) return `Overdue by ${Math.abs(days)} days`;
  if (days === -1) return 'Overdue by 1 day';
  if (days === 0) return 'Due today';
  if (days === 1) return 'Due tomorrow';
  return `Due in ${days} days`;
}

/** "Due in 9 days", "Due today", "Overdue by 3 days". */
export function dueLabel(dateISO: string | null | undefined): string {
  if (!dateISO) return 'Not set';
  const days = daysUntil(dateISO);
  if (days === null) return 'Not set';
  return relativeDueLabel(days);
}

/**
 * Parse a rupee input ("1,23,456.50", "₹500") into integer paise.
 * Returns null when the text is not a valid rupee amount with at most two decimals.
 */
export function rupeesToPaise(input: string): number | null {
  const cleaned = input.replace(/[₹,\s]/g, '');
  if (cleaned === '') return null;
  const match = /^(-)?(\d+)(?:\.(\d{1,2}))?$/.exec(cleaned);
  if (!match) return null;
  const sign = match[1] ? -1 : 1;
  const rupees = Number(match[2]);
  const paisePart = Number((match[3] ?? '').padEnd(2, '0') || '0');
  const paise = sign * (rupees * 100 + paisePart);
  if (!Number.isSafeInteger(paise)) return null;
  return paise;
}

/** Integer paise to an editable rupee string: 4811700 -> "48117", 1234 -> "12.34". */
export function paiseToRupeesInput(paise: number): string {
  const amount = Math.trunc(paise);
  const sign = amount < 0 ? '-' : '';
  const abs = Math.abs(amount);
  const rupees = Math.floor(abs / 100);
  const fraction = abs % 100;
  if (fraction === 0) return `${sign}${rupees}`;
  return `${sign}${rupees}.${String(fraction).padStart(2, '0')}`;
}
