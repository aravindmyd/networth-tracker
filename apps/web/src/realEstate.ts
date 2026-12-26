// Real-estate area × rate helpers shared by Add/Edit forms and the asset detail page.
// Money is integer paise; area is square feet. The backend is authoritative.

export const MAX_AREA_SQFT = 10_000_000;
export const MAX_RATE_PAISE_PER_SQFT = 1_000_000_000;
export const MAX_REAL_ESTATE_VALUE_PAISE = 9_000_000_000_000_000;
export const MAX_RATE_HISTORY_ENTRIES = 500;
export const MAX_RATE_NOTE_LENGTH = 200;

export interface RealEstateRateEntry {
  on: string;
  rate_paise_per_sqft: number;
  note?: string;
}

/** Parse an sq.ft area input: positive, finite, max 6 decimals and within backend bounds. */
export function parseAreaSqft(input: string): number | null {
  const trimmed = input.trim();
  if (!/^\d+(\.\d{1,6})?$/.test(trimmed)) return null;
  const value = Number(trimmed);
  if (!Number.isFinite(value) || value <= 0 || value > MAX_AREA_SQFT) return null;
  return value;
}

/** Parse a rupee-per-sq.ft input into positive integer paise within backend bounds. */
export function parseRatePaise(input: string, toPaise: (value: string) => number | null): number | null {
  const paise = toPaise(input);
  if (paise === null || paise <= 0 || paise > MAX_RATE_PAISE_PER_SQFT) return null;
  return paise;
}

/** Exact half-up integer value in paise for area (sq.ft) × rate (paise/sq.ft). */
export function realEstateValuePaise(areaInput: string, ratePaise: number): number | null {
  const area = parseAreaSqft(areaInput);
  if (area === null || !Number.isSafeInteger(ratePaise) || ratePaise <= 0) return null;
  if (ratePaise > MAX_RATE_PAISE_PER_SQFT) return null;
  const [whole, fraction = ''] = areaInput.trim().split('.');
  const scaledArea = BigInt(whole) * 1_000_000n + BigInt((fraction + '000000').slice(0, 6));
  const numerator = scaledArea * BigInt(ratePaise);
  const value = (numerator + 500_000n) / 1_000_000n;
  if (value > BigInt(MAX_REAL_ESTATE_VALUE_PAISE)) return null;
  return Number(value);
}

/** Read valid dated rate entries from asset details (oldest first). */
export function parseRateHistory(value: unknown): RealEstateRateEntry[] {
  if (!Array.isArray(value)) return [];
  const entries: RealEstateRateEntry[] = [];
  const seen = new Set<string>();
  for (const item of value) {
    if (!item || typeof item !== 'object') continue;
    const record = item as Record<string, unknown>;
    const on = typeof record.on === 'string' ? record.on.trim() : '';
    const rate = record.rate_paise_per_sqft;
    if (!/^\d{4}-\d{2}-\d{2}$/.test(on) || typeof rate !== 'number') continue;
    if (!Number.isSafeInteger(rate) || rate <= 0 || rate > MAX_RATE_PAISE_PER_SQFT) continue;
    if (seen.has(on)) continue;
    seen.add(on);
    const entry: RealEstateRateEntry = { on, rate_paise_per_sqft: rate };
    if (typeof record.note === 'string' && record.note.trim()) {
      entry.note = record.note.trim().slice(0, MAX_RATE_NOTE_LENGTH);
    }
    entries.push(entry);
  }
  entries.sort((a, b) => a.on.localeCompare(b.on));
  return entries;
}

/** Whether adding/replacing a dated rate entry stays within the 500-entry limit. */
export function canUpsertRateHistory(entries: RealEstateRateEntry[], on: string): boolean {
  return entries.some((item) => item.on === on) || entries.length < MAX_RATE_HISTORY_ENTRIES;
}

/**
 * Add or replace a dated rate entry, returning chronological entries. Replacing a date keeps
 * its existing note when the new entry has no note; callers enforce the 500-entry cap.
 */
export function upsertRateHistory(
  entries: RealEstateRateEntry[],
  entry: RealEstateRateEntry,
): RealEstateRateEntry[] {
  const existing = entries.find((item) => item.on === entry.on);
  const note = entry.note !== undefined ? entry.note : existing?.note;
  const next = entries.filter((item) => item.on !== entry.on).map((item) => ({ ...item }));
  next.push({
    on: entry.on,
    rate_paise_per_sqft: entry.rate_paise_per_sqft,
    ...(note ? { note } : {}),
  });
  next.sort((a, b) => a.on.localeCompare(b.on));
  return next;
}
